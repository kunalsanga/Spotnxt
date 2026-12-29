"""Scrape job state machine.

States: PENDING -> RUNNING -> COMPLETED
                     |-> RETRYING (transient) -> (requeue) -> PENDING
                     |-> RETRY_WAIT (rate-limit/circuit) -> (requeue) -> PENDING
                     |-> FAILED_PERMANENT (non-retryable)
                     |-> CANCELLED
                     |-> DEAD (dead-letter, attempts exhausted)

Failure classification (TASK 7 - temporary throttling must never become
permanent failure):

- ``rate_limit``  (SourceRateLimitError / circuit open) -> RETRY_WAIT with a
  cooldown-based retry time. Never FAILED_PERMANENT unless retries exhaust.
- ``transient``   (transport errors, generic source errors) -> RETRYING with
  exponential backoff -> DEAD when attempts are exhausted.
- ``permanent``   (resolution REJECTED, auth failure, code bugs) ->
  FAILED_PERMANENT immediately - retrying cannot fix these.

Recovery:
- ``sweep_stale_jobs`` requeues RUNNING jobs whose heartbeat is stale
  (worker crash). Pages already persisted are NOT lost - the ad upsert
  is idempotent by meta_ad_id.
- ``requeue_due_jobs`` moves RETRYING / RETRY_WAIT jobs back to PENDING
  once their backoff/cooldown window has passed.
"""
from __future__ import annotations

import logging
import math
import random
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import JobStatus, ScrapeJob

logger = logging.getLogger(__name__)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


async def create_jobs(
    session: AsyncSession,
    campaign_id: int,
    brand_ids: list[int],
    max_attempts: int = 3,
) -> int:
    """Create one PENDING job per (brand, campaign) - idempotent via
    the unique (brand_id, campaign_id) index (ignore existing)."""
    from sqlalchemy.dialects.postgresql import insert as pg_insert

    if not brand_ids:
        return 0
    stmt = pg_insert(ScrapeJob).values(
        [
            {
                "campaign_id": campaign_id,
                "brand_id": bid,
                "status": JobStatus.PENDING.value,
                "max_attempts": max_attempts,
            }
            for bid in brand_ids
        ]
    ).on_conflict_do_nothing(index_elements=["brand_id", "campaign_id"])
    result = await session.execute(stmt)
    await session.commit()
    created = result.rowcount if result.rowcount is not None else len(brand_ids)
    logger.info("Created %d scrape jobs for campaign %d", created, campaign_id)
    return created


async def claim_job(session: AsyncSession, max_attempts_cap: int | None = None, campaign_id: int | None = None) -> ScrapeJob | None:
    """Atomically claim the next PENDING job (skip locked, priority order).

    Returns the claimed job with status RUNNING, or None when the queue
    is empty. The caller MUST commit so other workers see the claim.
    If ``campaign_id`` is provided, only jobs for that campaign are claimed.
    """
    from sqlalchemy import text

    now = now_utc()
    where_clauses = [
        ScrapeJob.status == JobStatus.PENDING.value,
        (ScrapeJob.next_retry_at.is_(None)) | (ScrapeJob.next_retry_at <= now),
    ]
    if campaign_id is not None:
        where_clauses.append(ScrapeJob.campaign_id == campaign_id)
    stmt = (
        update(ScrapeJob)
        .where(
            ScrapeJob.id.in_(
                select(ScrapeJob.id)
                .where(
                    and_(*where_clauses)
                )
                .order_by(ScrapeJob.priority.desc(), ScrapeJob.id.asc())
                .limit(1)
                .with_for_update(skip_locked=True)
            )
        )
        .values(
            status=JobStatus.RUNNING.value,
            started_at=now,
            heartbeat_at=now,
        )
        .returning(ScrapeJob.id)
    )
    result = await session.execute(stmt)
    row = result.first()
    if row is None:
        return None
    job_id = row[0]
    job = await session.get(ScrapeJob, job_id)
    if job is not None and max_attempts_cap is not None and (job.max_attempts or 0) > max_attempts_cap:
        # Respect the runner's configured attempt cap (e.g. benchmark runs).
        job.max_attempts = max_attempts_cap
    return job


async def heartbeat(session: AsyncSession, job_id: int) -> None:
    await session.execute(
        update(ScrapeJob)
        .where(ScrapeJob.id == job_id)
        .values(heartbeat_at=now_utc())
    )


def complete_job_sync(
    job: ScrapeJob,
    ads_found: int,
    duration_ms: int | None = None,
) -> None:
    """Synchronous version for use within an already-open session.
    Avoids async overhead when caller already manages the session."""
    job.status = JobStatus.COMPLETED.value
    job.ads_found = ads_found
    job.duration_ms = duration_ms
    job.completed_at = now_utc()
    job.last_error = None


async def complete_job(
    session: AsyncSession,
    job: ScrapeJob,
    ads_found: int,
    duration_ms: int | None = None,
) -> None:
    complete_job_sync(job, ads_found, duration_ms)


async def fail_job(
    session: AsyncSession,
    job: ScrapeJob,
    error: str,
    backoff_base: float = 2.0,
    failure_kind: str = "transient",
    retry_after: float | None = None,
    rate_limit_base: float = 15.0,
    rate_limit_max: float = 300.0,
) -> None:
    """Record a job failure according to its failure class.

    ``failure_kind`` is one of:
    - ``"permanent"``  -> FAILED_PERMANENT immediately (never retried).
    - ``"rate_limit"`` -> RETRY_WAIT with a cooldown-based retry time;
      falls to FAILED_PERMANENT only when retries are exhausted.
    - ``"transient"``  -> RETRYING with exponential backoff -> DEAD when
      attempts are exhausted.

    ``retry_after`` optionally overrides the retry window (e.g. the source's
    cooldown / circuit cooldown remaining).
    """
    job.attempts = (job.attempts or 0) + 1
    job.last_error = error[:1024]
    max_attempts = job.max_attempts or 3

    if failure_kind == "permanent":
        job.status = JobStatus.FAILED_PERMANENT.value
        job.completed_at = now_utc()
        job.next_retry_at = None
        logger.warning(
            "Job %s for brand %s FAILED_PERMANENT: %s",
            job.id, job.brand_id, error[:200],
        )
        return

    if failure_kind == "rate_limit":
        if job.attempts >= max_attempts:
            job.status = JobStatus.FAILED_PERMANENT.value
            job.completed_at = now_utc()
            job.next_retry_at = None
            logger.warning(
                "Job %s for brand %s FAILED_PERMANENT after %d rate-limit retries: %s",
                job.id, job.brand_id, job.attempts, error[:200],
            )
            return
        job.status = JobStatus.RETRY_WAIT.value
        delay = _rate_limit_delay(job.attempts, retry_after, rate_limit_base, rate_limit_max)
        job.next_retry_at = now_utc() + timedelta(seconds=delay)
        logger.warning(
            "Job %s for brand %s -> RETRY_WAIT in %.0fs (%d/%d): %s",
            job.id, job.brand_id, delay, job.attempts, max_attempts, error[:200],
        )
        return

    # Transient (default) - existing semantics.
    if job.attempts >= max_attempts:
        job.status = JobStatus.DEAD.value
        job.completed_at = now_utc()
        logger.warning("Job %s for brand %s is DEAD after %d attempts: %s",
                       job.id, job.brand_id, job.attempts, error[:200])
    else:
        job.status = JobStatus.RETRYING.value
        delay = backoff_base * (2 ** (job.attempts - 1)) + random.uniform(0, backoff_base)
        job.next_retry_at = now_utc() + timedelta(seconds=delay)
        logger.warning("Job %s for brand %s -> RETRYING in %.0fs (%d/%d): %s",
                       job.id, job.brand_id, delay, job.attempts, max_attempts, error[:200])


def _rate_limit_delay(
    attempt: int,
    retry_after: float | None,
    base: float = 15.0,
    cap: float = 300.0,
) -> float:
    """Cooldown-based retry delay for rate-limit failures.

    Honors the source's Retry-After / circuit cooldown when provided,
    otherwise grows exponentially (15s, 30s, 60s, ... capped at ``cap``).
    """
    if retry_after is not None and retry_after > 0:
        return min(max(retry_after, base), cap)
    raw = base * (2 ** (attempt - 1))
    return min(raw + random.uniform(0, base), cap)


async def cancel_job(session: AsyncSession, job_id: int) -> None:
    await session.execute(
        update(ScrapeJob)
        .where(
            ScrapeJob.id == job_id,
            ScrapeJob.status.in_(["PENDING", "RETRYING", "RETRY_WAIT"]),
        )
        .values(status=JobStatus.CANCELLED.value)
    )


async def cancel_campaign_jobs(session: AsyncSession, campaign_id: int) -> int:
    result = await session.execute(
        update(ScrapeJob)
        .where(
            ScrapeJob.campaign_id == campaign_id,
            ScrapeJob.status.in_(["PENDING", "RETRYING", "RETRY_WAIT"]),
        )
        .values(status=JobStatus.CANCELLED.value)
    )
    return result.rowcount or 0


async def requeue_due_jobs(session: AsyncSession, campaign_id: int | None = None) -> int:
    """Move RETRYING / RETRY_WAIT jobs whose window passed back to PENDING."""
    now = now_utc()
    stmt = update(ScrapeJob).where(
        ScrapeJob.status.in_([JobStatus.RETRYING.value, JobStatus.RETRY_WAIT.value]),
        ScrapeJob.next_retry_at.is_not(None),
        ScrapeJob.next_retry_at <= now,
    )
    if campaign_id is not None:
        stmt = stmt.where(ScrapeJob.campaign_id == campaign_id)
    stmt = stmt.values(status=JobStatus.PENDING.value)
    result = await session.execute(stmt)
    return result.rowcount or 0


async def sweep_stale_jobs(session: AsyncSession, stale_seconds: int = 300) -> int:
    """Requeue RUNNING jobs whose heartbeat is stale (worker crash)."""
    cutoff = now_utc() - timedelta(seconds=stale_seconds)
    result = await session.execute(
        update(ScrapeJob)
        .where(
            ScrapeJob.status == JobStatus.RUNNING.value,
            (ScrapeJob.heartbeat_at.is_(None)) | (ScrapeJob.heartbeat_at < cutoff),
        )
        .values(status=JobStatus.PENDING.value, heartbeat_at=None)
    )
    if result.rowcount:
        logger.warning("Sweeper requeued %d stale RUNNING jobs", result.rowcount)
    return result.rowcount or 0


async def count_pending(session: AsyncSession, campaign_id: int) -> int:
    from sqlalchemy import func

    result = await session.execute(
        select(func.count())
        .select_from(ScrapeJob)
        .where(ScrapeJob.campaign_id == campaign_id, ScrapeJob.status == JobStatus.PENDING.value)
    )
    return int(result.scalar_one())


RETRYABLE_STATUSES = (JobStatus.RETRYING.value, JobStatus.RETRY_WAIT.value)


async def count_retryable(session: AsyncSession, campaign_id: int) -> int:
    """Number of jobs waiting for a retry window (RETRYING + RETRY_WAIT)."""
    from sqlalchemy import func

    result = await session.execute(
        select(func.count())
        .select_from(ScrapeJob)
        .where(
            ScrapeJob.campaign_id == campaign_id,
            ScrapeJob.status.in_(RETRYABLE_STATUSES),
        )
    )
    return int(result.scalar_one())


async def earliest_next_retry_at(
    session: AsyncSession, campaign_id: int
) -> datetime | None:
    """Earliest next_retry_at across retryable jobs (None when none exist)."""
    from sqlalchemy import func

    result = await session.execute(
        select(func.min(ScrapeJob.next_retry_at))
        .select_from(ScrapeJob)
        .where(
            ScrapeJob.campaign_id == campaign_id,
            ScrapeJob.status.in_(RETRYABLE_STATUSES),
            ScrapeJob.next_retry_at.is_not(None),
        )
    )
    return result.scalar_one()