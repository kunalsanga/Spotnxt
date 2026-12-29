#!/usr/bin/env python3
"""Meta Ads Intelligence Engine - benchmark harness.

Usage:
    python scripts/benchmark.py --brands 10 --fixture
    python scripts/benchmark.py --brands 100 --fixture
    python scripts/benchmark.py --brands 1000 --fixture
    python scripts/benchmark.py --dry-run --brands 1000
    python scripts/benchmark.py --brands 10 --brands-file brands.txt   # LIVE scrape

Modes:
    --dry-run   Plan only. No database writes, no external requests.
    --fixture   Deterministic synthetic data through the FULL pipeline
                (source -> normalizer -> upsert -> DB). No network.
    (default)   LIVE scrape against the Meta internal endpoint. Requires
                --brands-file (one brand per line: "Name" or "Name,page_id").

Measured: runtime, throughput, success rate, requests, latency (avg/p95),
retries, 429/403 counts, DB write time, peak RAM, CPU average.

Resource metrics (CPU/RAM) are process-level, sampled every 0.5s; on
CI/containers they are approximate and labelled as such in the report.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# Allow running from anywhere inside the repo.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import psutil  # noqa: E402
from sqlalchemy import select  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Meta Ads Intelligence benchmark")
    parser.add_argument("--brands", type=int, default=10, help="number of brands")
    parser.add_argument("--fixture", action="store_true", help="use deterministic fixture data (no network)")
    parser.add_argument("--dry-run", action="store_true", help="plan only; touch nothing")
    parser.add_argument("--brands-file", type=str, default=None, help="one brand per line: Name or Name,page_id")
    parser.add_argument("--concurrency", type=int, default=None, help="override MAX_CONCURRENCY")
    parser.add_argument("--country", type=str, default=None, help="override country (default US)")
    parser.add_argument("--ads-per-page", type=int, default=8, help="fixture ads per page")
    parser.add_argument("--pages-per-brand", type=int, default=2, help="fixture pages per brand")
    parser.add_argument("--duplicate-fraction", type=float, default=0.05, help="fixture cross-brand duplicate fraction (0..1)")
    parser.add_argument("--max-jobs", type=int, default=None, help="cap on jobs processed")
    parser.add_argument("--media", action="store_true", help="enable media ingestion (image downloads) after scraping")
    parser.add_argument("--report-file", type=str, default=None, help="write JSON report to this path")
    return parser.parse_args()


class ResourceSampler:
    """Background sampler of process CPU% and RSS (peak)."""

    def __init__(self, interval: float = 0.5) -> None:
        self.interval = interval
        self.proc = psutil.Process()
        self.cpu_samples: list[float] = []
        self.peak_rss_mb: float = 0.0
        self._task: asyncio.Task | None = None

    async def _sample(self) -> None:
        while True:
            try:
                self.cpu_samples.append(self.proc.cpu_percent(interval=None))
                self.peak_rss_mb = max(self.peak_rss_mb, self.proc.memory_info().rss / (1024 * 1024))
            except psutil.Error:  # pragma: no cover
                pass
            await asyncio.sleep(self.interval)

    def start(self) -> None:
        self.proc.cpu_percent(interval=None)  # prime the counter
        self._task = asyncio.create_task(self._sample())

    async def stop(self) -> dict:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        avg_cpu = sum(self.cpu_samples) / len(self.cpu_samples) if self.cpu_samples else 0.0
        return {
            "avg_cpu_percent": round(avg_cpu, 1),
            "peak_rss_mb": round(self.peak_rss_mb, 1),
        }


def fmt_duration(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    return f"{m}m {s:02d}s"


async def run_dry(args: argparse.Namespace) -> int:
    print("META ADS ENGINE BENCHMARK (DRY RUN)")
    print("=" * 60)
    print(f"Brands:              {args.brands}")
    print(f"Mode:                {'fixture' if args.fixture else 'LIVE (network)'}")
    print(f"Concurrency:         {args.concurrency or 'default (see env MAX_CONCURRENCY)'}")
    print(f"Country:             {args.country or 'US (env COUNTRY)'}")
    if args.fixture:
        print(f"Fixture:             {args.ads_per_page} ads/page x {args.pages_per_brand} pages/brand")
    print()
    print("Dry run: no database writes, no external requests performed.")
    print("Execute with --fixture (safe) or --brands-file (live) to actually run.")
    return 0


def apply_migrations() -> None:
    """Ensure schema exists (idempotent). Must run outside an event loop
    because Alembic's env.py calls asyncio.run() itself."""
    from alembic import command
    from alembic.config import Config

    root = Path(__file__).resolve().parents[1]
    cfg = Config(str(root / "alembic.ini"))
    command.upgrade(cfg, "head")


async def run_benchmark(args: argparse.Namespace) -> dict:
    from app.core.config import get_settings
    from app.db.session import create_engine_and_sessionmaker
    from app.schemas.brand import BrandIn
    from app.schemas.campaign import CampaignCreate
    from app.services import job_service
    from app.services.campaign_service import add_brands, create_campaign
    from app.services.scrape_runner import ScrapeRunner
    from app.sources import create_source

    settings = get_settings()
    if args.concurrency:
        settings.max_concurrency = args.concurrency
    if args.country:
        settings.country = args.country

    engine, session_factory = create_engine_and_sessionmaker(settings)

    # --- Build the brand list --------------------------------------------
    if args.fixture:
        brands = [
            BrandIn(name=f"Fixture Brand {i + 1}", page_id=str(1000000 + i))
            for i in range(args.brands)
        ]
        source = create_source(
            "fixture",
            ads_per_page=args.ads_per_page,
            pages_per_brand=args.pages_per_brand,
            duplicate_fraction=args.duplicate_fraction,
        )
    else:
        if not args.brands_file:
            print(
                "LIVE mode requires --brands-file (one brand per line: 'Name' or 'Name,page_id').\n"
                "Refusing to guess brand names or hit Meta without an explicit list.",
                file=sys.stderr,
            )
            raise SystemExit(2)
        brands = _read_brands_file(args.brands_file, args.brands)
        source = create_source(settings.meta_source)

    try:
        # --- Create campaign + jobs ---------------------------------------
        async with session_factory() as session:
            campaign = await create_campaign(
                session, CampaignCreate(name="benchmark", country=settings.country)
            )
            await add_brands(session, campaign.id, brands)
            pending = await job_service.count_pending(session, campaign.id)
            campaign_id = campaign.id

        print(f"Campaign {campaign_id}: {pending} pending jobs, concurrency={settings.max_concurrency}")

        # --- Run ----------------------------------------------------------
        sampler = ResourceSampler()
        sampler.start()
        started = time.perf_counter()
        runner = ScrapeRunner(source, session_factory, settings, max_concurrency=settings.max_concurrency)
        summary = await runner.run_campaign(campaign_id, max_jobs=args.max_jobs)
        runtime = time.perf_counter() - started
        resources = await sampler.stop()

        metrics = source.metrics()

        # Pull DB-truth campaign stats (TASK 11 reporting block) for the report.
        from app.models import Campaign
        async with session_factory() as session:
            stored = await session.get(Campaign, campaign_id)
            campaign_stats = dict(stored.stats or {}) if stored else None

        # --- Media ingestion (optional) -----------------------------------
        media_metrics = None
        if args.media:
            print("\nStarting media ingestion...")
            from unittest.mock import AsyncMock, MagicMock

            from app.services.media_downloader import DownloadMetrics, MediaDownloader
            from app.services.media_ingestion import MediaIngestionService
            from app.services.media_storage import LocalMediaStorage

            storage = LocalMediaStorage(base_dir=settings.media_storage_dir)

            # For fixture mode, create a mock transport that returns a small
            # fake PNG (media URLs from FixtureSource are not real).
            if hasattr(source, "_transport") and source._transport is not None:
                transport = source._transport
            else:
                _fake_png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
                mock_resp = MagicMock()
                mock_resp.status_code = 200
                mock_resp.text = _fake_png.decode("latin-1")
                mock_resp.headers = {"content-type": "image/png"}
                type(mock_resp).content = property(lambda self: _fake_png)
                mock_resp.header = lambda name: {"content-type": "image/png"}.get(name.lower())
                transport = AsyncMock()
                transport.request = AsyncMock(return_value=mock_resp)
                transport.close = AsyncMock()

            downloader = MediaDownloader(transport, storage, settings)
            # For fixture mode, override the rate limiter to unlimited
            # since we are downloading mock data, not hitting real endpoints.
            if source.name == "fixture":
                from app.core.rate_limiter import RateLimiter
                downloader._limiter = RateLimiter(10_000)
            ingester = MediaIngestionService(session_factory, downloader, settings)

            # Get brand IDs from the current campaign only
            async with session_factory() as session:
                from app.models import Brand, BrandStatus, ScrapeJob
                result = await session.execute(
                    select(ScrapeJob.brand_id).where(
                        ScrapeJob.campaign_id == campaign_id,
                        ScrapeJob.status == "COMPLETED",
                    ).distinct()
                )
                brand_ids = [row[0] for row in result.all()]
                if not brand_ids:
                    # Fallback: all processed brands
                    result2 = await session.execute(
                        select(Brand.id).where(Brand.status == BrandStatus.PROCESSED.value)
                    )
                    brand_ids = [row[0] for row in result2.all()]

            media_started = time.perf_counter()
            media_metrics = DownloadMetrics()
            for idx, bid in enumerate(brand_ids, 1):
                m = await ingester.ingest_for_brand(bid)
                media_metrics.total += m.total
                media_metrics.successful += m.successful
                media_metrics.failed += m.failed
                media_metrics.duplicate_url += m.duplicate_url
                media_metrics.total_bytes += m.total_bytes
                media_metrics.latencies.extend(m.latencies)
                if idx % 50 == 0 or idx == len(brand_ids):
                    print(f"  Media: {idx}/{len(brand_ids)} brands done ({media_metrics.successful} ok, {media_metrics.failed} failed)")
            media_runtime = time.perf_counter() - media_started
            print(f"  Media ingestion: {media_runtime:.1f}s, {media_metrics.successful} downloaded, {media_metrics.failed} failed")

        report = build_report(
            args, summary, metrics, resources, runtime, source.name,
            media_metrics, campaign_stats=campaign_stats,
        )
        _print_report(report)
        if args.report_file:
            _write_report(report, args.report_file)
        return report
    finally:
        await source.close()
        await engine.dispose()


def _read_brands_file(path: str, limit: int) -> list:
    """Parse 'Name' or 'Name,page_id' lines; skip blanks/comments."""
    from app.schemas.brand import BrandIn

    brands: list = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "," in line:
                name, page_id = line.split(",", 1)
                brands.append(BrandIn(name=name.strip(), page_id=page_id.strip()))
            else:
                brands.append(BrandIn(name=line))
            if len(brands) >= limit:
                break
    if not brands:
        raise SystemExit(f"No brands found in {path}")
    return brands


def _first_present(*values):
    """Return the first value that is not None (0.0 is a valid measurement)."""
    for value in values:
        if value is not None:
            return value
    return None


def build_report(args, summary: dict, metrics, resources: dict, runtime: float, source_name: str, media_metrics=None, campaign_stats: dict | None = None) -> dict:
    total = summary.get("jobs_total", 0)
    done = summary.get("jobs_completed", 0)
    failed = summary.get("jobs_failed", 0) + summary.get("jobs_dead", 0)
    success_rate = round(done / total * 100, 1) if total else 0.0
    ads_per_brand = round(summary.get("ads_found", 0) / done, 1) if done else 0.0
    throughput = round(done / (runtime / 60), 1) if runtime > 0 else 0.0
    requests = metrics.requests or 0
    request_rate = round(requests / runtime, 2) if runtime > 0 else 0.0
    report = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "brands_requested": args.brands,
        "source": source_name,
        "mode": "fixture" if args.fixture else "live",
        "runtime_s": round(runtime, 2),
        "runtime_human": fmt_duration(runtime),
        "throughput_brands_per_min": throughput,
        "success_rate_percent": success_rate,
        "jobs_total": total,
        "jobs_completed": done,
        "jobs_failed": failed,
        "jobs_dead": summary.get("jobs_dead", 0),
        "jobs_retry_wait": summary.get("jobs_retry_wait", 0),
        "ads_found": summary.get("ads_found", 0),
        "ads_inserted": summary.get("ads_inserted", 0),
        "ads_updated": summary.get("ads_updated", 0),
        "ads_per_brand": ads_per_brand,
        "ads_per_min": round(summary.get("ads_found", 0) / (runtime / 60), 1) if runtime > 0 else 0.0,
        "requests": requests,
        "request_rate_per_s": request_rate,
        "avg_request_s": round(metrics.avg_latency(), 3) if metrics.avg_latency() is not None else None,
        "p95_request_s": round(metrics.p95_latency(), 3) if metrics.p95_latency() is not None else None,
        "retries": metrics.retries,
        "http_429": metrics.http_429,
        "http_403": metrics.http_403,
        "other_errors": metrics.other_errors,
        "rate_limit_events": metrics.rate_limit_events,
        "circuit_open_count": metrics.circuit_open_count,
        "circuit_recovery_count": metrics.circuit_recovery_count,
        "cooldown_seconds": round(metrics.cooldown_seconds, 1),
        "db_write_s": round(summary.get("db_write_ms", 0) / 1000, 2),
        "phase_timing": {
            key: _first_present(
                (campaign_stats or {}).get(key), summary.get(key)
            )
            for key in (
                "avg_resolve_ms", "avg_first_page_ms",
                "avg_pagination_ms", "avg_db_write_ms",
            )
        },
        "avg_cpu_percent": resources["avg_cpu_percent"],
        "peak_rss_mb": resources["peak_rss_mb"],
        "resource_notes": "process-level psutil samples; approximate under containers/CI",
    }
    if media_metrics is not None:
        report["media"] = {
            "total_urls": media_metrics.total,
            "successful": media_metrics.successful,
            "failed": media_metrics.failed,
            "duplicate_url": media_metrics.duplicate_url,
            "total_bytes": media_metrics.total_bytes,
            "total_mb": round(media_metrics.total_bytes / (1024 * 1024), 2),
            "avg_latency_s": round(media_metrics.avg_latency(), 3) if media_metrics.avg_latency() is not None else None,
            "p95_latency_s": round(media_metrics.p95_latency(), 3) if media_metrics.p95_latency() is not None else None,
        }
    # TASK 16: merge DB-truth campaign stats (verification/D2C/outcomes,
    # brand timing percentiles, duplicate prevention) for before/after runs.
    if campaign_stats:
        for key in (
            "confirmed_brands", "review_brands", "rejected_brands",
            "d2c_brands", "non_d2c_brands", "unknown_brands",
            "zero_ad_brands", "new_ads", "updated_ads",
            "duplicate_ads_prevented", "wrong_match_count",
            "avg_brand_time", "median_brand_time", "p95_brand_time",
            "effective_rps", "effective_concurrency",
            "verification_breakdown", "d2c_breakdown", "outcome_breakdown",
            "db_total_ads",
        ):
            if key in campaign_stats:
                report[key] = campaign_stats[key]
    return report


def _print_report(report: dict) -> None:
    print()
    print("=" * 60)
    print("META ADS ENGINE BENCHMARK")
    print("=" * 60)
    print(f"Brands:            {report['brands_requested']}")
    print(f"Ads:               {report['ads_found']}  (inserted {report['ads_inserted']}, updated {report['ads_updated']})")
    print()
    print(f"Runtime:           {report['runtime_human']}")
    print(f"Throughput:        {report['throughput_brands_per_min']} brands/min")
    print()
    print(f"Success rate:      {report['success_rate_percent']}%")
    print(f"Jobs:              {report['jobs_completed']} completed, {report['jobs_failed']} failed/dead")
    print(f"Ads per brand:     {report['ads_per_brand']}")
    print()
    print(f"Requests:          {report['requests']}  ({report['request_rate_per_s']}/s)")
    print(f"Retries:           {report['retries']}")
    print(f"429:               {report['http_429']}")
    print(f"403:               {report['http_403']}")
    print(f"Other errors:      {report['other_errors']}")
    if report.get("circuit_open_count") or report.get("rate_limit_events"):
        print(
            f"Rate-limit events: {report.get('rate_limit_events', 0)}"
            f"  circuit opens: {report.get('circuit_open_count', 0)}"
            f"  recoveries: {report.get('circuit_recovery_count', 0)}"
        )
    print()
    print(f"Average request:   {_fmt_seconds(report['avg_request_s'])}")
    print(f"P95 request:       {_fmt_seconds(report['p95_request_s'])}")
    print(f"DB write time:     {report['db_write_s']}s")
    print()
    print(f"Peak RAM:          {report['peak_rss_mb']} MB")
    print(f"CPU average:       {report['avg_cpu_percent']}% (process)")
    # TASK 11/16 quality block (present when campaign stats were merged)
    if "confirmed_brands" in report:
        print()
        print(f"Confirmed:         {report['confirmed_brands']}  Review: {report.get('review_brands', 0)}  Rejected: {report.get('rejected_brands', 0)}")
        print(f"D2C/consumer:      {report.get('d2c_brands', 0)}  Unknown: {report.get('unknown_brands', 0)}")
        print(f"Zero-ad brands:    {report.get('zero_ad_brands', 0)}")
        print(f"Wrong matches:     {report.get('wrong_match_count', 0)}  Duplicates prevented: {report.get('duplicate_ads_prevented', 0)}")
        print(
            f"Brand time avg:    {report.get('avg_brand_time', 0)}s"
            f"  median: {report.get('median_brand_time', 0)}s"
            f"  p95: {report.get('p95_brand_time', 0)}s"
        )
    if "media" in report:
        m = report["media"]
        print(f"\nMedia URLs:         {m['total_urls']}")
        print(f"Media downloaded:   {m['successful']} ({m['total_mb']} MB)")
        print(f"Media failed:       {m['failed']}")
        print(f"Duplicate URLs:     {m['duplicate_url']}")
        if m["avg_latency_s"] is not None:
            print(f"Media avg latency:  {m['avg_latency_s']}s")
            print(f"Media p95 latency:  {m['p95_latency_s']}s")
    print(f"\nSource:            {report['source']}")
    print(f"Notes:             {report['resource_notes']}")
    print("=" * 60)


def _fmt_seconds(value: float | None) -> str:
    return f"{value}s" if value is not None else "n/a"


def _write_report(report: dict, path: str) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Report written to {target}")


async def main_async(args: argparse.Namespace) -> int:
    if args.dry_run:
        return await run_dry(args)
    await run_benchmark(args)
    return 0


def main() -> int:
    args = parse_args()
    if not args.dry_run:
        apply_migrations()
    return asyncio.run(main_async(args))


if __name__ == "__main__":
    raise SystemExit(main())