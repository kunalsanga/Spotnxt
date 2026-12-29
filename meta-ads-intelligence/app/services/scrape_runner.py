"""Async scrape runner: claims jobs, processes brands, persists ads.

Design:

- PostgreSQL-backed queue (no Redis in Phase 1): workers claim PENDING
  jobs atomically with ``SELECT ... FOR UPDATE SKIP LOCKED``.
- Bounded concurrency: at most ``max_concurrency`` brand jobs in flight
  per runner process.
- Each brand runs to completion of its page stream. Every page batch is
  upserted and committed BEFORE the next page is requested, so a failure
  on page N keeps pages 1..N-1 persisted (partial-failure safety).
- Heartbeat task refreshes ``heartbeat_at`` while a job runs; a crashed
  worker leaves a stale heartbeat and the sweeper requeues the job.
- Hard per-job timeout via ``asyncio.timeout``.
- Failures go through the job state machine (RETRYING -> requeue ->
  ... -> DEAD), never a bare restart of the whole campaign.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.circuit_breaker import CircuitOpenError
from app.core.config import Settings, get_settings
from app.core.meta_controller import GlobalMetaController
from app.core.logging import log_event
from app.core.retry import RetryExhaustedError
from app.models import Ad, Brand, BrandStatus, Campaign, CampaignStatus, ScrapeJob, JobStatus
from app.services import job_service
from app.services.ads import upsert_ads
from app.services.brand_qualification import D2CQualification, qualify_brand
from app.services.media_downloader import DownloadMetrics
from app.services.media_ingestion import MediaIngestionService
from app.services.outcome import classify_outcome
from app.sources.base import (
    BrandReference,
    MetaAdsSource,
    PageHit,
    SourceAuthError,
    SourceError,
    SourceRateLimitError,
)

logger = logging.getLogger(__name__)


# Maximum seconds the runner waits for a retry-wait job before re-checking.
RETRY_WAIT_TICK = 60.0


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _safe_div(numerator: float, denominator: int) -> float:
    """Integer/float division that never raises on zero denominator."""
    return round(numerator / denominator, 1) if denominator else 0.0


def _normalize_brand_name(name: str) -> str:
    """Normalize a brand name for matching."""
    return re.sub(r"[^a-z0-9]", "", name.lower())


# ---------------------------------------------------------------------------
# Failure classification (TASK 7)
# ---------------------------------------------------------------------------

# "permanent" markers in SourceError messages - retrying cannot fix these.
_PERMANENT_SOURCE_ERROR_MARKERS = ("rejected", "could not resolve", "typeahead")


def classify_failure(exc: BaseException) -> tuple[str, float | None]:
    """Map an exception to (failure_kind, retry_after).

    failure_kind is one of:
      - ``"rate_limit"``: temporary throttling - RETRY_WAIT, retry after cooldown.
      - ``"transient"`` : temporary transport/source problem - RETRYING, backoff.
      - ``"permanent"`` : retrying cannot help - FAILED_PERMANENT.
    """
    if isinstance(exc, SourceRateLimitError):
        return "rate_limit", getattr(exc, "retry_after", None)
    if isinstance(exc, CircuitOpenError):
        return "rate_limit", getattr(exc, "retry_after", None)
    if isinstance(exc, RetryExhaustedError):
        return "transient", None
    if isinstance(exc, (asyncio.TimeoutError, asyncio.CancelledError)):
        return "transient", None
    if isinstance(exc, httpx.TimeoutException) or isinstance(exc, httpx.NetworkError):
        return "transient", None
    if isinstance(exc, SourceAuthError):
        # Session/authentication failure - retrying cannot fix it.
        return "permanent", None
    if isinstance(exc, SourceError):
        message = str(exc).lower()
        if any(marker in message for marker in _PERMANENT_SOURCE_ERROR_MARKERS):
            return "permanent", None
        return "transient", None
    if isinstance(exc, (ValueError, TypeError, KeyError)):
        # Code/contract bugs will not fix themselves by retrying.
        return "permanent", None
    return "transient", None


class ScrapeRunner:
    """Runs scrape jobs for one or more campaigns against one source."""

    def __init__(
        self,
        source: MetaAdsSource,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings | None = None,
        max_concurrency: int | None = None,
        media_ingester: MediaIngestionService | None = None,
        meta_controller: GlobalMetaController | None = None,
    ) -> None:
        self.source = source
        self.session_factory = session_factory
        self._settings = settings or get_settings()
        self.max_concurrency = max_concurrency or self._settings.max_concurrency
        self._stop_event: asyncio.Event | None = None
        # Optional isolated media pipeline (TASK 9). When set, completed
        # brands are enqueued and their media is downloaded in the
        # background by a dedicated worker using its own rate limiter -
        # never consuming Meta API request capacity.
        self._media_ingester = media_ingester
        # Global Meta request controller - separates worker concurrency
        # from Meta API request rate. When provided, workers acquire
        # permission from this controller before making Meta API requests.
        self._meta_controller = meta_controller
        # In-run resolution cache: (normalized_name, country) -> BrandReference.
        # Only successful (non-rejected) resolutions are cached; a fresh run
        # re-resolves. Avoids repeat typeahead calls for repeated brand names.
        self._resolution_cache: dict[tuple[str, str], BrandReference] = {}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    async def run_campaign(
        self,
        campaign_id: int,
        *,
        max_jobs: int | None = None,
        stop_event: asyncio.Event | None = None,
        mark_campaign: bool = True,
    ) -> dict:
        """Process jobs for a campaign until the queue is empty (or capped).

        Returns a summary dict with counts for reporting/benchmarking.
        """
        self._stop_event = stop_event
        async with self.session_factory() as session:
            # Requeue jobs whose retry window passed; sweep stale RUNNING
            # jobs left by crashed workers.
            requeued = await job_service.requeue_due_jobs(session, campaign_id=campaign_id)
            swept = await job_service.sweep_stale_jobs(
                session, stale_seconds=self._settings.job_stale_seconds
            )
            await session.commit()
            if requeued:
                logger.info("Campaign %d: requeued %d due retries", campaign_id, requeued)
            if swept:
                logger.info("Sweeper requeued %d stale jobs before campaign %d", swept, campaign_id)

        started = time.perf_counter()
        summary = {
            "campaign_id": campaign_id,
            "jobs_total": 0,
            "jobs_completed": 0,
            "jobs_failed": 0,  # FAILED_PERMANENT only
            "jobs_dead": 0,
            "jobs_cancelled": 0,
            "jobs_retry_wait": 0,
            "jobs_retrying": 0,
            "ads_found": 0,
            "ads_inserted": 0,
            "ads_updated": 0,
            "db_write_ms": 0,
            "brands_processed": 0,
            # Phase timing aggregates (TASK 8)
            "resolve_ms": 0,
            "first_page_ms": 0,
            "pagination_ms": 0,
        }
        in_flight: dict[asyncio.Task, int] = {}
        claimed_job_ids: set[int] = set()
        stopping = False

        # Background media worker (TASK 9): completed brands with ads are
        # enqueued here and drained by a dedicated task with its own rate
        # limiter, so media never blocks brand jobs or the Meta API.
        media_metrics = DownloadMetrics()
        media_queue: asyncio.Queue | None = None
        media_worker: asyncio.Task | None = None
        if self._media_ingester is not None:
            media_queue = asyncio.Queue()
            media_worker = asyncio.create_task(
                self._media_worker(media_queue, media_metrics)
            )

        if mark_campaign:
            await self._set_campaign_status(campaign_id, CampaignStatus.RUNNING.value)

        # Adaptive concurrency: if the source has a rate limiter, use its
        # recommended concurrency; otherwise fall back to static max.
        effective_concurrency = self.max_concurrency
        if hasattr(self.source, '_limiter') and hasattr(self.source._limiter, 'effective_concurrency'):
            effective_concurrency = self.source._limiter.effective_concurrency
            logger.info("Starting campaign %d with adaptive concurrency=%d (max=%d)",
                        campaign_id, effective_concurrency, self.max_concurrency)

        async with self.session_factory() as session:
            while True:
                # ── Stop / cancel ───────────────────────────────────
                if self._stop_event is not None and self._stop_event.is_set() and not stopping:
                    logger.info("Campaign %d: stop requested - cancelling pending work", campaign_id)
                    cancelled = await job_service.cancel_campaign_jobs(session, campaign_id)
                    summary["jobs_cancelled"] += cancelled
                    await session.commit()
                    stopping = True  # drain in-flight work, stop claiming new jobs

                # ── Reap finished tasks ─────────────────────────────
                done = [t for t in in_flight if t.done()]
                for task in done:
                    job_id = in_flight.pop(task)
                    try:
                        result = task.result()
                    except asyncio.CancelledError:
                        summary["jobs_cancelled"] += 1
                        continue
                    except Exception:  # pragma: no cover - defensive
                        logger.exception("Unexpected runner task error for job %d", job_id)
                        continue
                    summary["jobs_completed"] += result.get("completed", 0)
                    summary["jobs_failed"] += result.get("failed", 0)
                    summary["jobs_dead"] += result.get("dead", 0)
                    summary["jobs_retry_wait"] += result.get("retry_wait", 0)
                    summary["jobs_retrying"] += result.get("retrying", 0)
                    summary["ads_found"] += result.get("ads_found", 0)
                    summary["ads_inserted"] += result.get("ads_inserted", 0)
                    summary["ads_updated"] += result.get("ads_updated", 0)
                    summary["db_write_ms"] += result.get("db_write_ms", 0)
                    summary["brands_processed"] += result.get("brand_processed", 0)
                    summary["resolve_ms"] += result.get("resolve_ms", 0)
                    summary["first_page_ms"] += result.get("first_page_ms", 0)
                    summary["pagination_ms"] += result.get("pagination_ms", 0)

                    # Enqueue the completed brand for background media
                    # download (isolated from Meta API rate limiting).
                    if (
                        media_queue is not None
                        and result.get("brand_processed")
                        and result.get("ads_found", 0) > 0
                    ):
                        media_queue.put_nowait(result["brand_id"])

                # ── Adaptive concurrency from rate limiter ──────────
                if hasattr(self.source, '_limiter') and hasattr(self.source._limiter, 'effective_concurrency'):
                    effective_concurrency = max(1, self.source._limiter.effective_concurrency)

                # ── Requeue retryable jobs whose window passed ──────
                requeued = await job_service.requeue_due_jobs(session, campaign_id=campaign_id)
                if requeued:
                    logger.info("Campaign %d: requeued %d due retry jobs", campaign_id, requeued)
                    await session.commit()

                # ── Fill the concurrency pool ───────────────────────
                if not stopping:
                    while len(in_flight) < effective_concurrency:
                        if max_jobs is not None and len(claimed_job_ids) >= max_jobs:
                            break
                        job = await job_service.claim_job(
                            session,
                            max_attempts_cap=self._settings.job_max_attempts,
                            campaign_id=campaign_id,
                        )
                        if job is None:
                            break
                        await session.commit()
                        if job.id not in claimed_job_ids:
                            claimed_job_ids.add(job.id)
                            summary["jobs_total"] = len(claimed_job_ids)
                        task = asyncio.create_task(self._process_job(job.id))
                        in_flight[task] = job.id

                if not in_flight:
                    # No running work. Are retryable jobs waiting for a window?
                    # If so, wait for the earliest retry time (bounded tick),
                    # then requeue and continue - temporary throttling must
                    # NOT end the campaign (TASK 7).
                    retryable = await job_service.count_retryable(session, campaign_id)
                    if retryable > 0 and not stopping:
                        earliest = await job_service.earliest_next_retry_at(session, campaign_id)
                        if earliest is not None:
                            wait = max(0.0, (earliest - now_utc()).total_seconds())
                            wait = min(wait, RETRY_WAIT_TICK)
                            if wait > 0:
                                if self._stop_event is not None and self._stop_event.is_set():
                                    break
                                logger.info(
                                    "Campaign %d: %d job(s) in retry window; waiting %.0fs",
                                    campaign_id, retryable, wait,
                                )
                                await asyncio.sleep(wait)
                                continue
                        # Due now (or already due) - requeue happened above.
                        continue
                    break
                # Wait for the next task to finish before reaping/filling.
                await asyncio.wait(in_flight.keys(), return_when=asyncio.FIRST_COMPLETED)

        # Drain the media queue so the campaign report carries complete
        # media metrics; then stop the worker. Errors here must never
        # mask the collection summary.
        if media_worker is not None and media_queue is not None:
            try:
                await media_queue.join()
                media_queue.put_nowait(None)
                await media_worker
            except Exception:  # noqa: BLE001 - media tail must not break finalize
                logger.exception("Campaign %d: media drain failed (reporting partial)", campaign_id)
                if not media_worker.done():
                    media_worker.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await media_worker
            summary.update(media_metrics.to_dict())

        summary["runtime_s"] = round(time.perf_counter() - started, 2)
        if mark_campaign:
            await self._finalize_campaign(campaign_id, summary)
        # Structured campaign completion event
        log_event(
            logger, "campaign_completed",
            level=logging.INFO,
            campaign_id=campaign_id,
            jobs_total=summary.get("jobs_total", 0),
            jobs_completed=summary.get("jobs_completed", 0),
            jobs_failed=summary.get("jobs_failed", 0),
            jobs_cancelled=summary.get("jobs_cancelled", 0),
            ads_found=summary.get("ads_found", 0),
            ads_inserted=summary.get("ads_inserted", 0),
            ads_updated=summary.get("ads_updated", 0),
            runtime_s=summary.get("runtime_s", 0),
        )
        return summary

    async def process_brand_direct(
        self,
        brand: Brand,
        campaign_id: int,
        *,
        max_ads: int | None = None,
        max_pages: int | None = None,
    ) -> tuple[int, int, int, int]:
        """Single-brand scrape outside the job queue (benchmark + tests).

        Returns (ads_found, ads_inserted, ads_updated, db_write_ms).
        """
        ref, qual = await self._resolve_brand_ref(brand)
        ads_found = inserted = updated = db_write_ms = 0
        async for batch in self.source.iter_brand_ads(
            ref,
            brand.country or self._settings.country,
            max_ads=max_ads or self._settings.max_ads_per_brand,
            max_pages=max_pages,
        ):
            if not batch.ads:
                continue
            async with self.session_factory() as session:
                write_started = time.perf_counter()
                i, u = await upsert_ads(
                    session,
                    brand_id=brand.id,
                    campaign_id=campaign_id,
                    ads=batch.ads,
                    data_source=self.source.name,
                )
                await session.commit()
                db_write_ms += int((time.perf_counter() - write_started) * 1000)
            ads_found += len(batch.ads)
            inserted += i
            updated += u
            if not batch.has_next_page:
                break
        # Persist brand status/outcome consistently with the job-queue path
        # (TASK 10): zero-ads is a legitimate ZERO_ADS outcome, not failure.
        async with self.session_factory() as session:
            stored = await session.get(Brand, brand.id)
            if stored is not None:
                stored.status = BrandStatus.PROCESSED.value
                stored.data_source = self.source.name
                stored.ads_found = (stored.ads_found or 0) + ads_found
                stored.attempt_count = (stored.attempt_count or 0) + 1
                stored.last_scraped_at = now_utc()
                stored.last_error = None
                stored.outcome = classify_outcome(
                    job_status=JobStatus.COMPLETED.value,
                    ads_found=ads_found,
                    verification_status=ref.brand_verification_status,
                    d2c_status=qual.status.value,
                ).value
                await session.commit()
        return ads_found, inserted, updated, db_write_ms

    # ------------------------------------------------------------------
    # Job processing
    # ------------------------------------------------------------------
    async def _process_job(self, job_id: int) -> dict:
        """Process one job to completion; never raises (results in dict)."""
        result = {
            "job_id": job_id,
            "brand_id": None,
            "completed": 0, "failed": 0, "dead": 0,
            "retry_wait": 0, "retrying": 0,
            "ads_found": 0, "ads_inserted": 0, "ads_updated": 0,
            "db_write_ms": 0,
            "brand_processed": 0,
        }
        started = time.perf_counter()
        heartbeat_task: asyncio.Task | None = None
        try:
            async with self.session_factory() as session:
                job = await session.get(ScrapeJob, job_id)
                if job is None or job.status != JobStatus.RUNNING.value:
                    return result
                brand = await session.get(Brand, job.brand_id)
                if brand is None:
                    raise SourceError(f"Brand {job.brand_id} missing for job {job_id}")

                heartbeat_task = asyncio.create_task(self._heartbeat_loop(job_id))
                ads_found = inserted = updated = 0
                db_write_ms = 0
                resolve_ms = 0
                first_page_ms = 0
                pagination_ms = 0

                log_event(
                    logger, "brand_started",
                    level=logging.INFO,
                    job_id=job_id,
                    brand_id=brand.id,
                    brand_name=brand.name,
                    source=self.source.name,
                )

                pages_processed = 0
                try:
                    async with asyncio.timeout(self._settings.job_timeout):
                        # ── Phase 1: brand resolution (typeahead + verify) ──
                        resolve_started = time.perf_counter()
                        ref, qual = await self._resolve_brand_ref(brand)
                        resolve_ms = int((time.perf_counter() - resolve_started) * 1000)

                        # Structured verification + D2C events (TASK 14)
                        log_event(
                            logger, "brand_verification",
                            level=logging.INFO,
                            job_id=job_id,
                            brand_id=brand.id,
                            requested_brand=brand.name,
                            resolved_page=ref.page_name,
                            page_id=ref.page_id,
                            verification_status=ref.brand_verification_status,
                            confidence=ref.brand_match_confidence,
                            reason=(ref.brand_verification_reason or "")[:200],
                        )
                        log_event(
                            logger, "d2c_classification",
                            level=logging.INFO,
                            job_id=job_id,
                            brand_id=brand.id,
                            d2c_status=qual.status.value,
                            d2c_confidence=qual.confidence,
                            reason=(qual.reason or "")[:200],
                        )

                        # ── Phase 2: ads pagination + DB writes ──
                        stream_started = time.perf_counter()
                        first_batch_seen = False
                        async for batch in self.source.iter_brand_ads(
                            ref,
                            brand.country or self._settings.country,
                            max_ads=self._settings.max_ads_per_brand,
                        ):
                            if not first_batch_seen:
                                first_batch_seen = True
                                first_page_ms = int((time.perf_counter() - stream_started) * 1000)
                                log_event(
                                    logger, "ads_fetch_started",
                                    level=logging.INFO,
                                    job_id=job_id,
                                    brand_id=brand.id,
                                    page_id=ref.page_id,
                                )
                            pages_processed += 1
                            if batch.ads:
                                write_started = time.perf_counter()
                                i, u = await upsert_ads(
                                    session,
                                    brand_id=brand.id,
                                    campaign_id=job.campaign_id,
                                    ads=batch.ads,
                                    data_source=self.source.name,
                                )
                                await session.commit()
                                db_write_ms += int((time.perf_counter() - write_started) * 1000)
                                ads_found += len(batch.ads)
                                inserted += i
                                updated += u
                                log_event(
                                    logger, "ads_page_fetched",
                                    level=logging.INFO,
                                    job_id=job_id,
                                    brand_id=brand.id,
                                    page_number=batch.page_number,
                                    ads_in_page=len(batch.ads),
                                    inserted=i,
                                    updated=u,
                                    has_next_page=batch.has_next_page,
                                )
                            else:
                                log_event(
                                    logger, "ads_page_empty",
                                    level=logging.INFO,
                                    job_id=job_id,
                                    brand_id=brand.id,
                                    page_number=batch.page_number,
                                    has_next_page=batch.has_next_page,
                                )
                            if not batch.has_next_page:
                                break
                        pagination_ms = int((time.perf_counter() - stream_started) * 1000)
                except asyncio.TimeoutError:
                    raise SourceError(
                        f"Job timed out after {self._settings.job_timeout}s"
                    ) from None

                duration_ms = int((time.perf_counter() - started) * 1000)
                # Update brand status (use tracked count instead of extra query)
                brand.status = BrandStatus.PROCESSED.value
                brand.data_source = self.source.name
                brand.ads_found = (brand.ads_found or 0) + ads_found
                brand.attempt_count = (brand.attempt_count or 0) + 1
                brand.last_scraped_at = now_utc()
                brand.last_error = None
                # Outcome classification (TASK 10): a completed job with zero
                # ads is a legitimate ZERO_ADS, not a failure.
                brand.outcome = classify_outcome(
                    job_status=JobStatus.COMPLETED.value,
                    ads_found=ads_found,
                    verification_status=ref.brand_verification_status,
                    d2c_status=qual.status.value,
                ).value
                job.pages_processed = pages_processed
                job.new_ads = inserted
                job.updated_ads = updated
                job_service.complete_job_sync(job, ads_found, duration_ms)
                job.last_error = None
                # Update campaign totals in same commit
                campaign = await session.get(Campaign, job.campaign_id)
                if campaign is not None:
                    campaign.total_ads = (campaign.total_ads or 0) + ads_found
                await session.commit()

            result.update(
                completed=1, brand_processed=1,
                brand_id=brand.id,
                ads_found=ads_found, ads_inserted=inserted, ads_updated=updated,
                db_write_ms=db_write_ms,
                resolve_ms=resolve_ms,
                first_page_ms=first_page_ms,
                pagination_ms=pagination_ms,
            )
            log_event(
                logger, "job_completed",
                level=logging.INFO,
                job_id=job_id,
                brand_id=brand.id,
                brand_name=brand.name,
                ads_found=ads_found,
                ads_inserted=inserted,
                ads_updated=updated,
                pages_processed=pages_processed,
                duration_ms=duration_ms,
                outcome=brand.outcome,
                verification_status=ref.brand_verification_status,
                d2c_status=qual.status.value,
            )
            log_event(
                logger, "brand_completed",
                level=logging.INFO,
                job_id=job_id,
                brand_id=brand.id,
                brand_name=brand.name,
                outcome=brand.outcome,
                ads_found=ads_found,
                duration_ms=duration_ms,
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - job-level failure handling
            error = str(exc)[:1000]
            failure_kind, retry_after = classify_failure(exc)
            log_event(
                logger, "job_failed",
                level=logging.WARNING,
                job_id=job_id,
                brand_id=job.brand_id if job else None,
                error=error[:500],
                error_type=type(exc).__name__,
                failure_kind=failure_kind,
            )
            async with self.session_factory() as session:
                job = await session.get(ScrapeJob, job_id)
                brand = await session.get(Brand, job.brand_id) if job else None
                if job is not None and job.status == JobStatus.RUNNING.value:
                    await job_service.fail_job(
                        session,
                        job,
                        error,
                        failure_kind=failure_kind,
                        retry_after=retry_after,
                        rate_limit_base=self._settings.rate_limit_backoff_base,
                        rate_limit_max=self._settings.rate_limit_backoff_max,
                    )
                    if brand is not None:
                        brand.attempt_count = (brand.attempt_count or 0) + 1
                        brand.last_error = error[:1024]
                        if job.status in (
                            JobStatus.FAILED_PERMANENT.value,
                            JobStatus.DEAD.value,
                        ):
                            # Only terminal failures mark the brand failed;
                            # retryable failures leave it pending for retry.
                            brand.status = BrandStatus.FAILED.value
                        # Outcome classification (TASK 10): terminal and
                        # retry-wait states both get an explicit label so
                        # reporting can distinguish rate limits from real
                        # resolution failures.
                        if job.status in (
                            JobStatus.FAILED_PERMANENT.value,
                            JobStatus.DEAD.value,
                            JobStatus.RETRY_WAIT.value,
                            JobStatus.RETRYING.value,
                        ):
                            brand.outcome = classify_outcome(
                                job_status=job.status,
                                ads_found=0,
                                failure_kind=failure_kind,
                                error_message=error,
                            ).value
                        # Track resolution failures specifically
                        if 'resolve' in error.lower() or 'typeahead' in error.lower() or 'sourceerror' in type(exc).__name__.lower():
                            brand.resolution_status = "failed"
                            brand.resolution_error = error[:1024]
                    await session.commit()
                    if job.status == JobStatus.FAILED_PERMANENT.value:
                        result["failed"] = 1
                    elif job.status == JobStatus.DEAD.value:
                        result["dead"] = 1
                    elif job.status == JobStatus.RETRY_WAIT.value:
                        result["retry_wait"] = 1
                    elif job.status == JobStatus.RETRYING.value:
                        result["retrying"] = 1
                    # Structured state-transition events (TASK 14).
                    if job.status == JobStatus.RETRY_WAIT.value:
                        next_retry = getattr(job, "next_retry_at", None)
                        log_event(
                            logger, "retry_scheduled",
                            level=logging.WARNING,
                            job_id=job_id,
                            brand_id=job.brand_id,
                            failure_kind=failure_kind,
                            retry_after=retry_after,
                            next_retry_at=str(next_retry) if next_retry else None,
                            attempt=job.attempts,
                        )
                    if job.status in (
                        JobStatus.FAILED_PERMANENT.value, JobStatus.DEAD.value,
                    ):
                        log_event(
                            logger, "brand_failed",
                            level=logging.WARNING,
                            job_id=job_id,
                            brand_id=job.brand_id,
                            failure_kind=failure_kind,
                            final_status=job.status,
                            outcome=brand.outcome if brand is not None else None,
                            error=error[:300],
                        )
        finally:
            if heartbeat_task is not None:
                heartbeat_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await heartbeat_task
        return result

    async def _media_worker(
        self,
        queue: asyncio.Queue,
        metrics: DownloadMetrics,
    ) -> None:
        """Drain the media queue in the background (TASK 9).

        Runs concurrently with collection using :class:`MediaIngestionService`
        which owns an independent rate limiter / concurrency / retry budget.
        A ``None`` sentinel stops the worker.
        """
        while True:
            brand_id = await queue.get()
            try:
                if brand_id is None:
                    break
                try:
                    batch = await self._media_ingester.ingest_for_brand(brand_id)
                    metrics.merge(batch)
                except Exception as exc:  # noqa: BLE001 - media must not kill collection
                    logger.warning("Media ingestion failed for brand %d: %s", brand_id, exc)
            finally:
                queue.task_done()

    async def _heartbeat_loop(self, job_id: int) -> None:
        """Refresh heartbeat_at every interval using its own session
        (avoids commit races with the processing session)."""
        interval = self._settings.job_heartbeat_interval
        while True:
            await asyncio.sleep(interval)
            try:
                async with self.session_factory() as session:
                    await job_service.heartbeat(session, job_id)
                    await session.commit()
            except Exception:  # noqa: BLE001 - heartbeat must never kill the job
                logger.debug("heartbeat for job %d failed (ignored)", job_id)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    async def _resolve_brand_ref(self, brand: Brand) -> tuple[BrandReference, D2CQualification]:
        """Resolve a page identity and qualify it. If the brand already has
        a page_id it is trusted; otherwise ask the source (typeahead) and
        persist the multi-signal verification result (status, confidence,
        reason, alternatives). REJECTED verifications raise so the job is
        never silently collected against a wrong page.

        Returns ``(reference, d2c_qualification)``.
        """
        # (type hints below use D2CQualification)
        if brand.page_id:
            ref = BrandReference(
                page_id=str(brand.page_id),
                page_name=brand.page_name or brand.name,
                source=self.source.name,
                resolution_status="resolved",
                resolution_score=1.0,
                resolution_reason="page_id provided directly",
                brand_verification_status="CONFIRMED",
                brand_match_confidence=1.0,
                brand_verification_reason="page_id provided directly",
            )
        else:
            cache_key = (_normalize_brand_name(brand.name), brand.country or self._settings.country)
            ref = self._resolution_cache.get(cache_key)
            if ref is None:
                ref = await self.source.resolve_brand(
                    brand.name, brand.country or self._settings.country
                )
                self._resolution_cache[cache_key] = ref

        # D2C / consumer-brand qualification (transparent, evidence-based).
        qual = qualify_brand(
            brand.name,
            PageHit(
                page_id=ref.page_id,
                page_name=ref.page_name,
                page_url=ref.page_url,
                category=ref.page_category,
                page_description=ref.page_description,
            ),
            min_confidence=self._settings.d2c_min_confidence,
        )

        async with self.session_factory() as session:
            stored = await session.get(Brand, brand.id)
            if stored is not None:
                stored.page_id = ref.page_id
                stored.page_name = ref.page_name
                stored.page_url = ref.page_url
                stored.category = ref.page_category or None
                stored.normalized_name = _normalize_brand_name(brand.name)
                stored.resolution_status = ref.resolution_status or "resolved"
                stored.resolution_score = ref.resolution_score
                stored.resolution_reason = ref.resolution_reason
                stored.brand_verification_status = ref.brand_verification_status
                stored.brand_match_confidence = ref.brand_match_confidence
                stored.brand_verification_reason = ref.brand_verification_reason
                stored.brand_verification_candidates = ref.alternatives
                stored.d2c_status = qual.status.value
                stored.d2c_confidence = qual.confidence
                stored.d2c_reason = qual.reason
                stored.data_source = self.source.name
            await session.commit()
        return ref, qual

    async def _count_brand_ads(self, session: AsyncSession, brand_id: int) -> int:
        result = await session.execute(
            select(func.count()).select_from(Ad).where(Ad.brand_id == brand_id)
        )
        return int(result.scalar_one())

    async def _set_campaign_status(self, campaign_id: int, status: str) -> None:
        async with self.session_factory() as session:
            campaign = await session.get(Campaign, campaign_id)
            if campaign is None:
                return
            campaign.status = status
            if status == CampaignStatus.RUNNING.value:
                campaign.started_at = now_utc()
            await session.commit()

    async def _finalize_campaign(self, campaign_id: int, summary: dict) -> None:
        # Use a completely new session to ensure we read committed state.
        async with self.session_factory() as session:
            # Invalidate the session cache and force a fresh connection.
            await session.invalidate()
            campaign = await session.get(Campaign, campaign_id)
            if campaign is None:
                return

            async def _count(statuses: list[str]) -> int:
                result = await session.execute(
                    select(func.count()).select_from(ScrapeJob).where(
                        ScrapeJob.campaign_id == campaign_id,
                        ScrapeJob.status.in_(statuses),
                    )
                )
                return int(result.scalar_one())

            # --- Reconcile from database (source of truth) ---
            db_completed = await _count([JobStatus.COMPLETED.value])
            db_failed = await _count([JobStatus.FAILED_PERMANENT.value, JobStatus.FAILED.value])
            db_dead = await _count([JobStatus.DEAD.value])
            db_cancelled = await _count([JobStatus.CANCELLED.value])
            # Non-terminal: still waiting for a retry window or never claimed.
            db_retryable = await _count(
                [
                    JobStatus.PENDING.value,
                    JobStatus.RUNNING.value,
                    JobStatus.RETRYING.value,
                    JobStatus.RETRY_WAIT.value,
                ]
            )
            db_total = await _count([s.value for s in JobStatus])
            ads_q = await session.execute(
                select(func.count()).select_from(Ad).where(Ad.campaign_id == campaign_id)
            )
            db_ads = int(ads_q.scalar_one())

            # --- Brand quality aggregates (TASKS 1/2/10/11) ---
            async def _brand_count(column, value: str) -> int:
                result = await session.execute(
                    select(func.count()).select_from(ScrapeJob).join(
                        Brand, ScrapeJob.brand_id == Brand.id
                    ).where(
                        ScrapeJob.campaign_id == campaign_id,
                        column == value,
                    )
                )
                return int(result.scalar_one())

            stats_verification: dict[str, int] = {}
            for status in ("CONFIRMED", "REVIEW", "REJECTED"):
                stats_verification[status.lower()] = await _brand_count(
                    Brand.brand_verification_status, status
                )
            stats_d2c: dict[str, int] = {}
            for d2c in (
                "D2C", "CONSUMER_BRAND", "RETAILER", "MARKETPLACE",
                "B2B", "ENTERPRISE", "MEDIA", "NONPROFIT", "OTHER", "UNKNOWN",
            ):
                stats_d2c[d2c.lower()] = await _brand_count(Brand.d2c_status, d2c)
            stats_outcomes: dict[str, int] = {}
            outcome_rows = await session.execute(
                select(Brand.outcome, func.count()).select_from(ScrapeJob).join(
                    Brand, ScrapeJob.brand_id == Brand.id
                ).where(
                    ScrapeJob.campaign_id == campaign_id,
                    Brand.outcome.is_not(None),
                ).group_by(Brand.outcome)
            )
            for outcome_value, n in outcome_rows.all():
                stats_outcomes[str(outcome_value)] = int(n)

            # Brand duration percentiles from completed jobs (TASK 8/11).
            duration_rows = await session.execute(
                select(ScrapeJob.duration_ms).where(
                    ScrapeJob.campaign_id == campaign_id,
                    ScrapeJob.status == JobStatus.COMPLETED.value,
                    ScrapeJob.duration_ms.is_not(None),
                )
            )
            durations_ms = sorted(int(d) for (d,) in duration_rows.all() if d is not None)

            def _pct(p: float) -> float:
                if not durations_ms:
                    return 0.0
                idx = min(len(durations_ms) - 1, int(len(durations_ms) * p))
                return round(durations_ms[idx] / 1000.0, 2)

            total_new_updated = (
                summary.get("ads_inserted", 0) + summary.get("ads_updated", 0)
            )

            campaign.completed_brands = db_completed
            campaign.failed_brands = db_failed + db_dead
            campaign.total_ads = db_ads
            campaign.total_brands = db_total

            # --- Terminal state decision (TASK 7) ---
            # A campaign is NEVER COMPLETED while retryable jobs are
            # unresolved. If the run was interrupted (stop/max_jobs), leave it
            # RUNNING so a resume finishes the retryable jobs.
            if db_retryable > 0:
                if db_cancelled > 0:
                    campaign.status = CampaignStatus.CANCELLED.value
                else:
                    campaign.status = CampaignStatus.RUNNING.value
            elif db_failed + db_dead > 0:
                campaign.status = CampaignStatus.FAILED.value
            elif db_total > 0:
                campaign.status = CampaignStatus.COMPLETED.value
                campaign.completed_at = now_utc()

            campaign.duration_ms = summary.get("runtime_s", 0) * 1000
            # Merge runner summary into stats, but override with DB counts
            stats = dict(summary)
            stats["db_completed_brands"] = db_completed
            stats["db_failed_brands"] = db_failed + db_dead
            stats["db_dead_brands"] = db_dead
            stats["db_cancelled_brands"] = db_cancelled
            stats["db_retryable_brands"] = db_retryable
            stats["db_total_brands"] = db_total
            stats["db_total_ads"] = db_ads
            stats["jobs_retry_wait"] = summary.get("jobs_retry_wait", 0)
            stats["jobs_retrying"] = summary.get("jobs_retrying", 0)
            # Phase timing averages (TASK 8) - per completed brand
            stats["avg_resolve_ms"] = _safe_div(summary.get("resolve_ms", 0), db_completed)
            stats["avg_first_page_ms"] = _safe_div(summary.get("first_page_ms", 0), db_completed)
            stats["avg_pagination_ms"] = _safe_div(summary.get("pagination_ms", 0), db_completed)
            stats["avg_db_write_ms"] = _safe_div(summary.get("db_write_ms", 0), db_completed)

            # --- Full campaign reporting block (TASK 11) ---
            stats["confirmed_brands"] = stats_verification["confirmed"]
            stats["review_brands"] = stats_verification["review"]
            stats["rejected_brands"] = stats_verification["rejected"]
            stats["d2c_brands"] = (
                stats_d2c.get("d2c", 0)
                + stats_d2c.get("consumer_brand", 0)
            )
            stats["non_d2c_brands"] = sum(stats_d2c.values()) - stats["d2c_brands"]
            stats["unknown_brands"] = stats_d2c.get("unknown", 0)
            stats["verification_breakdown"] = stats_verification
            stats["d2c_breakdown"] = stats_d2c
            stats["outcome_breakdown"] = stats_outcomes
            stats["zero_ad_brands"] = stats_outcomes.get("ZERO_ADS", 0)
            stats["new_ads"] = summary.get("ads_inserted", 0)
            stats["updated_ads"] = summary.get("ads_updated", 0)
            stats["duplicate_ads_prevented"] = max(
                0, total_new_updated - db_ads
            )
            stats["wrong_match_count"] = (
                stats_verification["rejected"] + stats_outcomes.get("WRONG_PAGE", 0)
            )
            completed = max(1, db_completed)
            stats["throughput"] = round(db_completed / (summary.get("runtime_s", 0) / 60), 2) if summary.get("runtime_s") else 0.0
            stats["avg_brand_time"] = _safe_div(
                sum(durations_ms), completed
            ) / 1000.0
            stats["median_brand_time"] = _pct(0.5)
            stats["p95_brand_time"] = _pct(0.95)

            # --- Source observability (TASK 6) ---
            try:
                metrics = self.source.metrics()
                stats["requests"] = metrics.requests
                stats["total_429"] = metrics.http_429
                stats["total_403"] = metrics.http_403
                stats["retry_count"] = metrics.retries
                stats["rate_limit_events"] = metrics.rate_limit_events
                stats["cooldown_seconds"] = round(metrics.cooldown_seconds, 1)
                stats["circuit_open_count"] = metrics.circuit_open_count
                stats["circuit_recovery_count"] = metrics.circuit_recovery_count
                if hasattr(self.source, "_limiter"):
                    lim = self.source._limiter.stats()
                    stats["effective_rps"] = lim.get("effective_rps")
                    stats["effective_concurrency"] = lim.get("effective_concurrency")
                if hasattr(self.source, "_breaker"):
                    stats["circuit_state"] = self.source._breaker.stats()
            except Exception:  # noqa: BLE001 - stats must never break finalize
                logger.debug("Could not collect source metrics for campaign %d", campaign_id)

            campaign.stats = stats
            await session.commit()


async def run_brands_direct(
    source: MetaAdsSource,
    session_factory: async_sessionmaker[AsyncSession],
    brands: Iterable[Brand],
    campaign_id: int,
    settings: Settings | None = None,
    concurrency: int = 4,
) -> dict:
    """Convenience wrapper: scrape an explicit list of brands concurrently
    (used by the benchmark harness). Returns the same summary shape as
    ``run_campaign`` for a single logical run."""
    settings = settings or get_settings()
    runner = ScrapeRunner(source, session_factory, settings, max_concurrency=concurrency)
    sem = asyncio.Semaphore(concurrency)
    summary = {
        "brands_total": 0, "brands_ok": 0, "brands_failed": 0,
        "ads_found": 0, "ads_inserted": 0, "ads_updated": 0, "db_write_ms": 0,
    }

    async def one(brand: Brand) -> None:
        async with sem:
            try:
                found, ins, upd, db_ms = await runner.process_brand_direct(brand, campaign_id)
                summary["brands_ok"] += 1
                summary["ads_found"] += found
                summary["ads_inserted"] += ins
                summary["ads_updated"] += upd
                summary["db_write_ms"] += db_ms
            except Exception as exc:  # noqa: BLE001
                summary["brands_failed"] += 1
                logger.warning("brand=%s direct scrape failed: %s", brand.name, exc)

    brands = list(brands)
    summary["brands_total"] = len(brands)
    await asyncio.gather(*(one(b) for b in brands))
    return summary