#!/usr/bin/env python3
"""Meta Ads Intelligence Engine - 1,000 Brand Collection Script.

Production entry point for collecting real Meta Ads for 1,000 consumer/DTC brands.

Usage:
    python scripts/collect_1000.py --brands-file scripts/brands_live_1000.txt
    python scripts/collect_1000.py --brands-file scripts/brands_live_1000.txt --concurrency 4 --download-media
    python scripts/collect_1000.py --brands-file scripts/brands_live_1000.txt --max-brands 10  # test run

Features:
    - Brand name → Meta page resolution via typeahead
    - Real Meta Ad Library collection via internal GraphQL endpoint
    - Full pagination across all ad pages per brand
    - PostgreSQL persistence with idempotent upsert (no duplicate ads)
    - Resume from previous incomplete runs
    - Structured human-readable terminal logs
    - Live progress dashboard
    - Final campaign report (JSON + CSV)
    - Media download (optional)
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import logging
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.db.session import create_engine_and_sessionmaker, dispose_engine
from app.models import Ad, Brand, BrandStatus, Campaign, CampaignStatus, MediaAsset, ScrapeJob, JobStatus
from app.schemas.brand import BrandIn
from app.schemas.campaign import CampaignCreate
from app.services import job_service
from app.services.campaign_service import add_brands, create_campaign
from app.services.media_ingestion import build_media_pipeline
from app.services.scrape_runner import ScrapeRunner
from app.sources import create_source

logger = logging.getLogger("collect")

# ── Progress display ──────────────────────────────────────────────────

class ProgressDisplay:
    """Maintains and prints the live collection progress."""

    def __init__(self, total_brands: int, campaign_name: str, source_name: str, concurrency: int) -> None:
        self.total = total_brands
        self.campaign_name = campaign_name
        self.source_name = source_name
        self.concurrency = concurrency
        self.started_at = time.time()
        self.completed = 0
        self.failed = 0
        self.total_ads = 0
        self.new_ads = 0
        self.updated_ads = 0
        self.total_requests = 0
        self.retries = 0
        self.http_403 = 0
        self.http_429 = 0
        self.db_stored = 0
        self.duplicates_prevented = 0
        self.brand_results: list[dict] = []
        self._last_dashboard = 0.0

    def print_header(self) -> None:
        print()
        print("=" * 64)
        print("META ADS INTELLIGENCE ENGINE")
        print("BRAND COLLECTION")
        print("=" * 64)
        print(f"Campaign: {self.campaign_name}")
        print(f"Source: Meta Ad Library")
        print(f"Mode: LIVE")
        print(f"Concurrency: {self.concurrency}")
        print(f"Total brands: {self.total}")
        print("=" * 64)
        print()

    def print_brand_result(self, idx: int, name: str, result: dict) -> None:
        self.completed += 1 if result.get("status") == "completed" else 0
        self.failed += 1 if result.get("status") == "failed" else 0
        ads = result.get("ads_found", 0)
        new = result.get("new_ads", 0)
        updated = result.get("updated_ads", 0)
        pages = result.get("pages", 0)
        duration = result.get("duration_s", 0)
        page_id = result.get("page_id", "")
        error = result.get("error", "")

        status_icon = "✓" if result.get("status") == "completed" else "✗"
        status_color = "" if result.get("status") == "completed" else ""

        print(f"[{idx:03d}/{self.total}] {name}")
        if page_id:
            print(f"  [OK] Page resolved: {result.get('page_name', name)}")
            print(f"  [OK] Page ID: {page_id}")
            if result.get("page_url"):
                print(f"  [OK] Page URL: {result['page_url']}")
        else:
            print(f"  [!!] Resolution failed: {error or 'No page found'}")

        if ads > 0:
            print(f"  -> Fetching ads...")
            for p in range(1, pages + 1):
                page_ads = result.get(f"page_{p}_ads", 0)
                print(f"  -> Page {p}: {page_ads} ads")
            print(f"  [OK] Ads collected: {ads}")
            print(f"  [OK] New ads: {new}")
            if updated > 0:
                print(f"  [UP] Updated ads: {updated}")
        elif result.get("status") == "completed":
            print(f"  -> No ads found")

        print(f"  [OK] Job completed in {duration:.1f}s")

        if error and result.get("status") == "failed":
            print(f"  [!!] Error: {error[:200]}")
        print()

        self.total_ads += ads
        self.new_ads += new
        self.updated_ads += updated
        self.brand_results.append(result)

    def print_progress_dashboard(self, force: bool = False) -> None:
        now = time.time()
        if not force and (now - self._last_dashboard) < 10:
            return
        self._last_dashboard = now
        elapsed = now - self.started_at
        elapsed_str = _fmt_duration(elapsed)
        avg_brand = elapsed / self.completed if self.completed else 0
        rate = self.completed / (elapsed / 60) if elapsed > 0 else 0

        # Get metrics from source if available
        remaining = self.total - self.completed - self.failed

        print()
        print("=" * 64)
        print("LIVE COLLECTION PROGRESS")
        print("=" * 64)
        print()
        print("Brands:")
        print(f"  Completed: {self.completed:4d} / {self.total}")
        print(f"  Failed:    {self.failed:4d}")
        print(f"  Remaining: {remaining:4d}")
        print()
        print("Ads:")
        print(f"  Collected: {self.total_ads:,}")
        print(f"  New:       {self.new_ads:,}")
        print(f"  Updated:   {self.updated_ads:,}")
        print()
        print("Performance:")
        print(f"  Runtime: {elapsed_str}")
        print(f"  Avg brand: {avg_brand:.1f}s")
        print(f"  Rate: {rate:.1f} brands/min")
        print()
        print(f"  Database:")
        print(f"  Ads stored: {self.db_stored:,}")
        print(f"  Duplicates prevented: {self.duplicates_prevented:,}")
        print("=" * 64)
        print()


def _fmt_duration(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    if h > 0:
        return f"{h}h {m:02d}m {s:02d}s"
    return f"{m}m {s:02d}s"


# ── Brand file parsing ────────────────────────────────────────────────

def read_brands_file(path: str, limit: int | None = None) -> list[str]:
    """Read brand names from a text file (one per line)."""
    brands: list[str] = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            # Support "Name,page_id" format
            name = line.split(",")[0].strip()
            if name:
                brands.append(name)
            if limit and len(brands) >= limit:
                break
    return brands


# ── Main collection logic ─────────────────────────────────────────────

async def run_collection(args: argparse.Namespace) -> dict:
    """Run the 1,000-brand collection."""
    settings = get_settings()

    # Override settings from args
    if args.concurrency:
        settings.max_concurrency = args.concurrency
    if args.country:
        settings.country = args.country
    if args.max_ads_per_brand:
        settings.max_ads_per_brand = args.max_ads_per_brand

    # Create engine
    engine, session_factory = create_engine_and_sessionmaker(settings)
    source = None
    stop_event = asyncio.Event()

    # Set up graceful shutdown
    loop = asyncio.get_running_loop()
    original_sigint = loop.call_later(0, lambda: None)  # placeholder

    def _handle_shutdown(sig_name: str) -> None:
        if stop_event.is_set():
            print(f"\n\nForce exit requested (second {sig_name}). Exiting immediately.")
            import os
            os._exit(1)
        print(f"\n\nGraceful shutdown requested ({sig_name}). Finishing current jobs...")
        stop_event.set()

    import signal
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _handle_shutdown, sig.name)
        except (NotImplementedError, AttributeError):
            pass  # Windows doesn't support add_signal_handler

    try:
        # Determine source
        source_name = "fixture" if args.fixture else "internal"

        # Resume or create campaign
        if args.resume:
            campaign_id = args.resume
            async with session_factory() as session:
                campaign = await session.get(Campaign, campaign_id)
                if campaign is None:
                    print(f"Campaign {campaign_id} not found.", file=sys.stderr)
                    return {}
                campaign_name = campaign.name
                total_brands = campaign.total_brands
                print(f"Resuming campaign {campaign_id}: {campaign.name} ({total_brands} brands)")
        else:
            # Read brands
            brands_list = read_brands_file(args.brands_file, args.max_brands)
            total_brands = len(brands_list)
            if total_brands == 0:
                print("No brands found in file.", file=sys.stderr)
                return {}
            campaign_name = f"{datetime.now().strftime('%Y-%m-%d')}-{total_brands}-brands"

            # Create campaign
            async with session_factory() as session:
                campaign = await create_campaign(
                    session, CampaignCreate(name=campaign_name, country=settings.country)
                )
                campaign.total_brands = total_brands
                await session.commit()
                campaign_id = campaign.id

            # Add brands to campaign
            brand_ins = [BrandIn(name=name) for name in brands_list]
            async with session_factory() as session:
                brands_added, jobs_created = await add_brands(session, campaign_id, brand_ins)
                print(f"Campaign {campaign_id}: {brands_added} brands, {jobs_created} jobs")

        # Set up source
        if args.fixture:
            source = create_source(
                "fixture",
                ads_per_page=args.ads_per_page or 8,
                pages_per_brand=args.pages_per_brand or 3,
            )
        else:
            source = create_source(settings.meta_source)

        # Progress display
        progress = ProgressDisplay(total_brands, campaign_name, source_name, settings.max_concurrency)
        progress.print_header()

        # Optional media pipeline (TASK 9): built lazily and passed to the
        # runner, which downloads media in the background with its own
        # rate limiter - fully isolated from Meta API request capacity.
        media_ingester = None
        if args.download_media and settings.media_enabled:
            transport = getattr(source, "_transport", None)
            media_ingester = build_media_pipeline(
                session_factory,
                settings,
                transport=transport,
                fixture_mode=args.fixture,
            )
            print("Media pipeline enabled (isolated downloader, background).")

        # Run collection
        runner = ScrapeRunner(
            source, session_factory, settings,
            max_concurrency=settings.max_concurrency,
            media_ingester=media_ingester,
        )

        # Collect metrics from source
        metrics = source.metrics()

        started = time.time()
        summary = await runner.run_campaign(
            campaign_id,
            max_jobs=total_brands,
            stop_event=stop_event,
            mark_campaign=True,
        )
        runtime = time.time() - started

        # Gather per-brand results from scrape jobs
        async with session_factory() as session:
            jobs_result = await session.execute(
                select(ScrapeJob, Brand.name, Brand.page_id, Brand.page_name, Brand.page_url, Brand.resolution_status, Brand.resolution_error)
                .join(Brand, ScrapeJob.brand_id == Brand.id)
                .where(ScrapeJob.campaign_id == campaign_id)
                .order_by(ScrapeJob.id)
            )
            for job, brand_name, page_id, page_name, page_url, resolution_status, resolution_error in jobs_result.all():
                result = {
                    "name": brand_name,
                    "page_id": page_id or "",
                    "page_name": page_name or brand_name,
                    "page_url": page_url or "",
                    "status": "completed" if job.status == "COMPLETED" else "failed",
                    "ads_found": job.ads_found or 0,
                    "new_ads": job.new_ads or 0,
                    "updated_ads": job.updated_ads or 0,
                    "pages": job.pages_processed or 0,
                    "requests": job.requests_made or 0,
                    "retries": job.retries or 0,
                    "duration_s": (job.duration_ms / 1000) if job.duration_ms else 0,
                    "error": job.last_error or "",
                    "resolution_status": resolution_status or "",
                    "resolution_error": resolution_error or "",
                }
                progress.print_brand_result(
                    len(progress.brand_results) + 1, brand_name, result
                )
                progress.print_progress_dashboard()

        # Final dashboard
        progress.print_progress_dashboard(force=True)

        # Gather DB stats
        async with session_factory() as session:
            ads_count = int((await session.execute(select(func.count()).select_from(Ad))).scalar_one())
            media_count = int((await session.execute(select(func.count()).select_from(MediaAsset))).scalar_one())
            unique_meta_ids = int((await session.execute(
                select(func.count(func.distinct(Ad.meta_ad_id)))
            )).scalar_one())
            progress.db_stored = ads_count
            progress.duplicates_prevented = progress.total_ads - unique_meta_ids if progress.total_ads > unique_meta_ids else 0

        # Print final report
        _print_final_report(progress, runtime, metrics, summary)

        # Write report files
        if args.report_file:
            report = _build_report(progress, runtime, metrics, summary, args)
            _write_json_report(report, args.report_file)
            csv_path = args.report_file.replace(".json", ".csv")
            _write_csv_report(progress, csv_path)

        return summary

    finally:
        if source is not None:
            await source.close()
        await dispose_engine()


def _apply_migrations() -> None:
    """Run Alembic migrations."""
    from alembic import command
    from alembic.config import Config
    root = Path(__file__).resolve().parents[1]
    cfg = Config(str(root / "alembic.ini"))
    command.upgrade(cfg, "head")


def _print_final_report(progress: ProgressDisplay, runtime: float, metrics, summary: dict) -> None:
    """Print the final collection report."""
    elapsed_str = _fmt_duration(runtime)
    avg_brand = runtime / progress.completed if progress.completed else 0
    rate = progress.completed / (runtime / 60) if runtime > 0 else 0

    # Count resolution outcomes
    resolved = sum(1 for r in progress.brand_results if r.get("resolution_status") == "resolved")
    rejected = sum(1 for r in progress.brand_results if r.get("resolution_status") == "rejected_low_confidence")
    not_found = sum(1 for r in progress.brand_results if r.get("status") == "failed" and not r.get("page_id"))
    rate_limited = sum(1 for r in progress.brand_results if "rate limit" in (r.get("error", "").lower()))

    print()
    print("=" * 64)
    print("COLLECTION COMPLETE")
    print("=" * 64)
    print()
    print("Brands:")
    print(f"  Attempted:  {progress.total}")
    print(f"  Completed:  {progress.completed}")
    print(f"  Failed:     {progress.failed}")
    print(f"  Resolved:   {resolved}")
    print(f"  Rejected:   {rejected}")
    print(f"  Not found:  {not_found}")
    print(f"  Rate-limit: {rate_limited}")
    print()
    print("Ads:")
    print(f"  Collected:  {progress.total_ads:,}")
    print(f"  New:        {progress.new_ads:,}")
    print(f"  Updated:    {progress.updated_ads:,}")
    print()
    print("Network:")
    if metrics:
        print(f"  Requests:     {metrics.requests:,}")
        print(f"  Successful:   {metrics.requests - metrics.retries - metrics.http_403 - metrics.http_429:,}")
        print(f"  HTTP 403:     {metrics.http_403:,}")
        print(f"  HTTP 429:     {metrics.http_429:,}")
        print(f"  Retries:      {metrics.retries:,}")
        if metrics.avg_latency():
            print(f"  Avg latency:  {metrics.avg_latency():.3f}s")
        if metrics.p95_latency():
            print(f"  P95 latency:  {metrics.p95_latency():.3f}s")
    print()
    print("Performance:")
    print(f"  Runtime:    {elapsed_str}")
    print(f"  Avg brand:  {avg_brand:.1f}s")
    print(f"  Throughput: {rate:.1f} brands/min")
    print()
    print("Database:")
    print(f"  Ads stored:          {progress.db_stored:,}")
    print(f"  Duplicates prevented: {progress.duplicates_prevented:,}")
    if summary.get("media_total"):
        print()
        print("Media (isolated pipeline):")
        print(f"  Assets:    {summary['media_total']:,}")
        print(f"  Success:   {summary.get('media_successful', 0):,}")
        print(f"  Failed:    {summary.get('media_failed', 0):,}")
        print(f"  Skipped:   {summary.get('media_skipped', 0):,}")
        print(f"  Retries:   {summary.get('media_retry_count', 0):,}")
        print(f"  429s:      {summary.get('media_rate_limited', 0):,}")
        print(f"  403s:      {summary.get('media_forbidden', 0):,}")
        print(f"  Timeouts:  {summary.get('media_timeout_count', 0):,}")
    print("=" * 64)
    print()


def _build_report(progress: ProgressDisplay, runtime: float, metrics, summary: dict, args: argparse.Namespace) -> dict:
    """Build the JSON report."""
    elapsed_str = _fmt_duration(runtime)
    avg_brand = runtime / progress.completed if progress.completed else 0
    rate = progress.completed / (runtime / 60) if runtime > 0 else 0

    report = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "campaign_name": progress.campaign_name,
        "source": progress.source_name,
        "mode": "fixture" if args.fixture else "live",
        "total_brands": progress.total,
        "completed_brands": progress.completed,
        "failed_brands": progress.failed,
        "total_ads": progress.total_ads,
        "new_ads": progress.new_ads,
        "updated_ads": progress.updated_ads,
        "db_stored": progress.db_stored,
        "duplicates_prevented": progress.duplicates_prevented,
        "runtime_s": round(runtime, 2),
        "runtime_human": elapsed_str,
        "avg_brand_s": round(avg_brand, 1),
        "throughput_brands_per_min": round(rate, 1),
        "per_brand_results": progress.brand_results,
    }

    if metrics:
        report["metrics"] = {
            "requests": metrics.requests,
            "retries": metrics.retries,
            "http_403": metrics.http_403,
            "http_429": metrics.http_429,
            "avg_latency_s": round(metrics.avg_latency(), 3) if metrics.avg_latency() else None,
            "p95_latency_s": round(metrics.p95_latency(), 3) if metrics.p95_latency() else None,
        }

    media_keys = [k for k in summary if k.startswith("media_")]
    if media_keys:
        report["media"] = {k: summary[k] for k in media_keys}

    return report


def _write_json_report(report: dict, path: str) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print(f"Report written to {target}")


def _write_csv_report(progress: ProgressDisplay, path: str) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "name", "page_id", "page_name", "page_url", "status",
        "ads_found", "new_ads", "updated_ads", "pages", "requests",
        "retries", "duration_s", "error", "resolution_status",
    ]
    with open(target, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for r in progress.brand_results:
            writer.writerow(r)
    print(f"CSV report written to {target}")


# ── CLI ───────────────────────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Meta Ads Intelligence - 1,000 Brand Collection"
    )
    parser.add_argument(
        "--brands-file", type=str, required=True,
        help="Path to brands file (one brand per line)"
    )
    parser.add_argument("--concurrency", type=int, default=4, help="Max concurrent brand jobs")
    parser.add_argument("--country", type=str, default="US", help="Country code")
    parser.add_argument("--max-pages", type=int, default=None, help="Max pages per brand")
    parser.add_argument("--max-ads-per-brand", type=int, default=None, help="Max ads per brand")
    parser.add_argument("--max-brands", type=int, default=None, help="Limit number of brands (for testing)")
    parser.add_argument("--fixture", action="store_true", help="Use fixture data (no network)")
    parser.add_argument("--download-media", action="store_true", help="Download media after scraping")
    parser.add_argument("--report-file", type=str, default=None, help="Path for JSON report output")
    parser.add_argument("--ads-per-page", type=int, default=8, help="Fixture ads per page")
    parser.add_argument("--pages-per-brand", type=int, default=3, help="Fixture pages per brand")
    parser.add_argument("--resume", type=int, default=None, help="Resume an existing campaign by ID")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s - %(message)s",
        stream=sys.stdout,
    )
    # Set LOG_JSON=false for human-readable output
    import os
    os.environ["LOG_JSON"] = "false"
    os.environ["LOG_LEVEL"] = "WARNING"  # Quiet the app loggers, we do our own display

    summary = asyncio.run(run_collection(args))
    return 0 if summary else 1


if __name__ == "__main__":
    raise SystemExit(main())
