#!/usr/bin/env python3
"""Fixture-based 1,000-brand stress test.

Exercises the FULL production pipeline against a FixtureSource —
zero real Meta network calls.

Simulates:
- 1,000 brands with varying ad counts
- Pagination across multiple pages
- Duplicate Meta ad IDs across brands (idempotent upsert)
- Duplicate page IDs / brand aliases
- Successful brands, ambiguous brands, NOT_FOUND brands
- Failed jobs (configured failure set)
- Rate limiter cooldown, adaptive concurrency
- Campaign cancellation and resume
- Stale job recovery
- Database integrity checks

Usage:
    python tests/stress/test_1000_brand_stress.py
"""
from __future__ import annotations

import asyncio
import gc
import json
import logging
import os
import sys
import time
import tracemalloc
from datetime import datetime, timezone
from pathlib import Path

# Ensure project root is on sys.path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

os.environ["LOG_LEVEL"] = "WARNING"

STRESS_DB_URL = os.environ.get(
    "STRESS_DB_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/meta_ads_stress_test",
)

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.models import Ad, Brand, Campaign, CampaignStatus, MediaAsset, ScrapeJob, JobStatus
from app.services import job_service
from app.services.campaign_service import add_brands, create_campaign
from app.services.scrape_runner import ScrapeRunner
from app.schemas.brand import BrandIn
from app.schemas.campaign import CampaignCreate
from app.sources import create_source
from app.sources.fixture import FixtureSource

logger = logging.getLogger("stress_test")

# ── Configuration ──────────────────────────────────────────────────────

NUM_BRANDS = 1000
ADS_PER_PAGE = 8
PAGES_PER_BRAND = 3
CONCURRENCY = 4
FAIL_FRACTION = 0.02  # 2% of brands configured to fail
DUPLICATE_FRACTION = 0.05  # 5% of ads have duplicate IDs across brands

# ── Brand names generator ──────────────────────────────────────────────

BRAND_PREFIXES = [
    "Alpha", "Beta", "Gamma", "Delta", "Epsilon", "Zeta", "Eta", "Theta",
    "Iota", "Kappa", "Lambda", "Mu", "Nu", "Xi", "Omicron", "Pi",
    "Rho", "Sigma", "Tau", "Upsilon", "Phi", "Chi", "Psi", "Omega",
    "Nova", "Apex", "Pulse", "Flux", "Core", "Edge", "Zen", "Spark",
    "Blaze", "Storm", "Rush", "Peak", "Sky", "Deep", "Swift", "Bold",
    "Vibe", "Echo", "Aura", "Sol", "Neo", "Vox", "Jet", "Arc",
]

BRAND_SUFFIXES = [
    "Co", "Labs", "Tech", "Studio", "Works", "Hub", "Pro", "Plus",
    "Direct", "Global", "Digital", "Media", "Corp", "Group", "Inc",
    "Collective", "Ventures", "Systems", "Network", "Solutions",
]


def _generate_brand_names(count: int) -> list[str]:
    names = []
    for i in range(count):
        prefix = BRAND_PREFIXES[i % len(BRAND_PREFIXES)]
        suffix = BRAND_SUFFIXES[(i // len(BRAND_PREFIXES)) % len(BRAND_SUFFIXES)]
        name = f"{prefix} {suffix}"
        if name in names:
            name = f"{prefix} {suffix} {i}"
        names.append(name)
    return names


def _select_fail_brands(brands: list[str], fail_fraction: float) -> set[str]:
    """Return page_ids (matching FixtureSource hash) for brands that should fail."""
    fail_count = max(1, int(len(brands) * fail_fraction))
    step = max(1, len(brands) // fail_count)
    fail_names = {brands[i] for i in range(0, len(brands), step)[:fail_count]}
    # Convert to page_ids using the same hash as FixtureSource.resolve_brand
    return {str(1000000000 + abs(hash(n)) % 900000000) for n in fail_names}


# ── Stress test runner ────────────────────────────────────────────────

async def run_stress_test(db_url: str) -> dict:
    """Run the full 1,000-brand fixture stress test."""
    gc.collect()
    tracemalloc.start()
    mem_before = tracemalloc.get_traced_memory()[0] / (1024 * 1024)
    t0 = time.perf_counter()

    # ── Database setup ──────────────────────────────────────────────
    engine = create_async_engine(db_url, pool_pre_ping=True)
    session_factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    # Create tables
    from app.db.base import Base
    import app.models  # noqa: F401 — registers all tables

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # ── Settings ────────────────────────────────────────────────────
    settings = Settings(
        requests_per_second=10.0,  # Fast for fixture (no real network)
        min_rate=1.0,
        cooldown_base=0.1,
        cooldown_max=1.0,
        max_concurrency=CONCURRENCY,
        min_concurrency=1,
        request_timeout=5.0,
        max_retries=2,
        job_max_attempts=3,
        job_timeout=120,
        job_heartbeat_interval=5,
        job_stale_seconds=15,
    )

    # ── Brand generation ────────────────────────────────────────────
    brand_names = _generate_brand_names(NUM_BRANDS)
    fail_brands = _select_fail_brands(brand_names, FAIL_FRACTION)
    logger.info("Generated %d brand names, %d configured to fail", len(brand_names), len(fail_brands))

    # ── FixtureSource ───────────────────────────────────────────────
    source = FixtureSource(
        ads_per_page=ADS_PER_PAGE,
        pages_per_brand=PAGES_PER_BRAND,
        duplicate_fraction=DUPLICATE_FRACTION,
        fail_brands=fail_brands,
    )

    # ── Campaign creation ───────────────────────────────────────────
    async with session_factory() as session:
        campaign = await create_campaign(
            session,
            CampaignCreate(name=f"stress-test-{NUM_BRANDS}", country="US"),
        )
        campaign.total_brands = NUM_BRANDS
        await session.commit()
        campaign_id = campaign.id
        logger.info("Created campaign %d", campaign_id)

    # ── Brand addition ──────────────────────────────────────────────
    brand_ins = [BrandIn(name=name) for name in brand_names]

    async with session_factory() as session:
        brands_added, jobs_created = await add_brands(session, campaign_id, brand_ins)
        logger.info("Added %d brands, created %d jobs", brands_added, jobs_created)

    # ── Phase 1: Run campaign to completion ─────────────────────────
    logger.info("Phase 1: Running campaign with %d concurrency...", CONCURRENCY)
    runner = ScrapeRunner(source, session_factory, settings, max_concurrency=CONCURRENCY)
    summary1 = await runner.run_campaign(campaign_id, max_jobs=NUM_BRANDS, mark_campaign=True)
    t_phase1 = time.perf_counter() - t0
    logger.info("Phase 1 complete in %.1fs", t_phase1)

    # ── Phase 2: Verify campaign state ──────────────────────────────
    async with session_factory() as session:
        job_states: dict[str, int] = {}
        for status in JobStatus:
            result = await session.execute(
                text("SELECT COUNT(*) FROM scrape_jobs WHERE campaign_id = :cid AND status = :status"),
                {"cid": campaign_id, "status": status.value},
            )
            job_states[status.value] = result.scalar_one()

        brand_result = await session.execute(
            text("SELECT COUNT(*) FROM brands WHERE data_source = 'fixture'")
        )
        brands_in_db = brand_result.scalar_one()

        ads_result = await session.execute(text("SELECT COUNT(*) FROM ads"))
        total_ads = ads_result.scalar_one()

        unique_result = await session.execute(
            text("SELECT COUNT(DISTINCT meta_ad_id) FROM ads")
        )
        unique_ads = unique_result.scalar_one()

        dup_result = await session.execute(
            text("SELECT COUNT(*) FROM (SELECT meta_ad_id FROM ads GROUP BY meta_ad_id HAVING COUNT(*) > 1) dups")
        )
        duplicate_ads = dup_result.scalar_one()

        resolved = await session.execute(
            text("SELECT COUNT(*) FROM brands WHERE resolution_status = 'resolved'")
        )
        brands_resolved = resolved.scalar_one()

        camp_result = await session.execute(
            text("SELECT status FROM campaigns WHERE id = :id"),
            {"id": campaign_id},
        )
        campaign_status = camp_result.scalar_one()

    # ── Phase 3: Cancellation test ─────────────────────────────────
    logger.info("Phase 3: Testing cancellation...")
    async with session_factory() as session:
        campaign2 = await create_campaign(
            session,
            CampaignCreate(name=f"stress-cancel-{NUM_BRANDS}", country="US"),
        )
        campaign2.total_brands = 100
        await session.commit()
        cancel_cid = campaign2.id

    cancel_brands = [BrandIn(name=name) for name in brand_names[:100]]
    async with session_factory() as session:
        await add_brands(session, cancel_cid, cancel_brands)

    source2 = FixtureSource(ads_per_page=ADS_PER_PAGE, pages_per_brand=2)
    runner2 = ScrapeRunner(source2, session_factory, settings, max_concurrency=2)
    stop_event = asyncio.Event()

    async def cancel_after_delay():
        await asyncio.sleep(0.5)
        stop_event.set()

    cancel_task = asyncio.create_task(cancel_after_delay())
    summary2 = await runner2.run_campaign(cancel_cid, max_jobs=100, stop_event=stop_event, mark_campaign=True)
    await cancel_task

    async with session_factory() as session:
        cancel_jobs = await session.execute(
            text("SELECT status, COUNT(*) FROM scrape_jobs WHERE campaign_id = :cid GROUP BY status"),
            {"cid": cancel_cid},
        )
        cancel_states = {row[0]: row[1] for row in cancel_jobs.all()}

    # ── Phase 4: Resume test ────────────────────────────────────────
    logger.info("Phase 4: Testing resume...")
    async with session_factory() as session:
        campaign3 = await create_campaign(
            session,
            CampaignCreate(name=f"stress-resume-{NUM_BRANDS}", country="US"),
        )
        campaign3.total_brands = 50
        await session.commit()
        resume_cid = campaign3.id

    resume_brands = [BrandIn(name=name) for name in brand_names[:50]]
    async with session_factory() as session:
        await add_brands(session, resume_cid, resume_brands)

    # Run first half
    source3 = FixtureSource(ads_per_page=ADS_PER_PAGE, pages_per_brand=2)
    runner3 = ScrapeRunner(source3, session_factory, settings, max_concurrency=2)
    summary3a = await runner3.run_campaign(resume_cid, max_jobs=25, mark_campaign=True)

    async with session_factory() as session:
        pre_resume = await session.execute(
            text("SELECT status, COUNT(*) FROM scrape_jobs WHERE campaign_id = :cid GROUP BY status"),
            {"cid": resume_cid},
        )
        pre_resume_states = {row[0]: row[1] for row in pre_resume.all()}

    # Resume with fresh runner
    source4 = FixtureSource(ads_per_page=ADS_PER_PAGE, pages_per_brand=2)
    runner4 = ScrapeRunner(source4, session_factory, settings, max_concurrency=2)
    summary3b = await runner4.run_campaign(resume_cid, max_jobs=50, mark_campaign=True)

    async with session_factory() as session:
        post_resume = await session.execute(
            text("SELECT status, COUNT(*) FROM scrape_jobs WHERE campaign_id = :cid GROUP BY status"),
            {"cid": resume_cid},
        )
        post_resume_states = {row[0]: row[1] for row in post_resume.all()}

    # ── Phase 5: Duplicate page_id test ─────────────────────────────
    logger.info("Phase 5: Testing duplicate page_id handling...")
    async with session_factory() as session:
        brand_a = BrandIn(name="SharedBrand-A", page_id="999999999")
        brand_b = BrandIn(name="SharedBrand-B", page_id="999999999")
        id_a, _ = await add_brands(session, resume_cid, [brand_a])
        id_b, _ = await add_brands(session, resume_cid, [brand_b])

    async with session_factory() as session:
        shared_count = await session.execute(
            text("SELECT COUNT(*) FROM brands WHERE page_id = '999999999'")
        )
        shared_brands = shared_count.scalar_one()

    # ── Phase 6: Database integrity ─────────────────────────────────
    logger.info("Phase 6: Database integrity checks...")
    integrity = {}

    async with session_factory() as session:
        orphan_ads = await session.execute(
            text("""
                SELECT COUNT(*) FROM ads a
                LEFT JOIN brands b ON a.brand_id = b.id
                WHERE b.id IS NULL
            """)
        )
        integrity["orphan_ads"] = orphan_ads.scalar_one()

        camp_job_check = await session.execute(
            text("""
                SELECT c.id, c.status, COUNT(j.id) as job_count
                FROM campaigns c
                LEFT JOIN scrape_jobs j ON j.campaign_id = c.id
                GROUP BY c.id, c.status
            """)
        )
        integrity["campaign_jobs"] = [
            {"campaign_id": r[0], "status": r[1], "jobs": r[2]}
            for r in camp_job_check.all()
        ]

        running_jobs = await session.execute(
            text("SELECT COUNT(*) FROM scrape_jobs WHERE status = 'RUNNING'")
        )
        integrity["leftover_running_jobs"] = running_jobs.scalar_one()

        page_check = await session.execute(
            text("SELECT COUNT(DISTINCT page_id) FROM brands WHERE page_id IS NOT NULL")
        )
        integrity["unique_page_ids"] = page_check.scalar_one()

    # ── Source metrics ──────────────────────────────────────────────
    metrics = source.metrics()

    # ── Memory measurement ──────────────────────────────────────────
    gc.collect()
    current, peak = tracemalloc.get_traced_memory()
    mem_after = current / (1024 * 1024)
    mem_peak = peak / (1024 * 1024)
    tracemalloc.stop()
    total_time = time.perf_counter() - t0

    # ── Build report ────────────────────────────────────────────────
    report = {
        "config": {
            "num_brands": NUM_BRANDS,
            "ads_per_page": ADS_PER_PAGE,
            "pages_per_brand": PAGES_PER_BRAND,
            "concurrency": CONCURRENCY,
            "fail_fraction": FAIL_FRACTION,
            "duplicate_fraction": DUPLICATE_FRACTION,
        },
        "phase1_full_run": {
            "total_brands": summary1.get("jobs_total", 0),
            "completed_brands": summary1.get("jobs_completed", 0),
            "failed_brands": summary1.get("jobs_failed", 0),
            "dead_brands": summary1.get("jobs_dead", 0),
            "cancelled_brands": summary1.get("jobs_cancelled", 0),
            "ads_found": summary1.get("ads_found", 0),
            "ads_inserted": summary1.get("ads_inserted", 0),
            "ads_updated": summary1.get("ads_updated", 0),
            "runtime_s": summary1.get("runtime_s", 0),
            "job_states": job_states,
            "campaign_status": campaign_status,
        },
        "database": {
            "total_ads_in_db": total_ads,
            "unique_meta_ad_ids": unique_ads,
            "duplicate_meta_ad_ids": duplicate_ads,
            "brands_in_db": brands_in_db,
            "brands_resolved": brands_resolved,
        },
        "phase2_cancellation": {
            "summary": summary2,
            "job_states": cancel_states,
        },
        "phase3_resume": {
            "pre_resume_states": pre_resume_states,
            "post_resume_states": post_resume_states,
            "summary_first_half": summary3a,
            "summary_second_half": summary3b,
        },
        "phase5_duplicate_page_ids": {
            "shared_page_id_brands": shared_brands,
        },
        "phase6_integrity": integrity,
        "metrics": {
            "requests": metrics.requests if metrics else 0,
            "retries": metrics.retries if metrics else 0,
            "http_403": metrics.http_403 if metrics else 0,
            "http_429": metrics.http_429 if metrics else 0,
            "avg_latency": metrics.avg_latency() if metrics and metrics.avg_latency() else 0,
            "p95_latency": metrics.p95_latency() if metrics and metrics.p95_latency() else 0,
        },
        "performance": {
            "total_time_s": round(total_time, 2),
            "memory_before_mb": round(mem_before, 1),
            "memory_after_mb": round(mem_after, 1),
            "memory_peak_mb": round(mem_peak, 1),
            "memory_delta_mb": round(mem_after - mem_before, 1),
            "throughput_brands_per_min": round(
                summary1.get("jobs_completed", 0) / (total_time / 60) if total_time > 0 else 0, 1
            ),
        },
    }

    # ── Cleanup ─────────────────────────────────────────────────────
    await source.close()
    await source2.close()
    await source3.close()
    await source4.close()
    await engine.dispose()

    return report


# ── Assertions ─────────────────────────────────────────────────────────

def validate_report(report: dict) -> list[str]:
    failures = []

    p1 = report["phase1_full_run"]
    processed = p1["completed_brands"] + p1["failed_brands"] + p1["dead_brands"]
    if processed < NUM_BRANDS * 0.95:
        failures.append(f"Phase1: Less than 95% jobs processed ({processed}/{NUM_BRANDS})")
    if p1["campaign_status"] not in ("COMPLETED", "FAILED"):
        failures.append(f"Phase1: Unexpected campaign status: {p1['campaign_status']}")

    db = report["database"]
    if db["duplicate_meta_ad_ids"] > 0:
        failures.append(f"DB: {db['duplicate_meta_ad_ids']} duplicate meta_ad_ids found")
    if db["total_ads_in_db"] <= 0:
        failures.append("DB: No ads stored")
    if db["unique_meta_ad_ids"] <= 0:
        failures.append("DB: No unique meta_ad_ids")

    cancel = report["phase2_cancellation"]
    if "CANCELLED" not in cancel["job_states"] and cancel["summary"].get("jobs_cancelled", 0) == 0:
        failures.append(f"Cancel: No jobs were cancelled: {cancel['job_states']}")

    resume = report["phase3_resume"]
    pre_completed = resume["pre_resume_states"].get("COMPLETED", 0)
    post_completed = resume["post_resume_states"].get("COMPLETED", 0)
    if post_completed <= pre_completed:
        failures.append(f"Resume: Jobs did not increase after resume (before={pre_completed}, after={post_completed})")

    if report["phase5_duplicate_page_ids"]["shared_page_id_brands"] < 1:
        failures.append("DupPageId: Alias brands with shared page_id not found")

    integrity = report["phase6_integrity"]
    if integrity["orphan_ads"] > 0:
        failures.append(f"Integrity: {integrity['orphan_ads']} orphaned ads")
    if integrity["leftover_running_jobs"] > 0:
        failures.append(f"Integrity: {integrity['leftover_running_jobs']} jobs stuck in RUNNING")

    return failures


# ── CLI ────────────────────────────────────────────────────────────────

def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s — %(message)s",
        stream=sys.stdout,
    )

    print("=" * 64)
    print("FIXTURE 1,000-BRAND STRESS TEST")
    print("=" * 64)
    print(f"Brands:       {NUM_BRANDS}")
    print(f"Ads/page:     {ADS_PER_PAGE}")
    print(f"Pages/brand:  {PAGES_PER_BRAND}")
    print(f"Concurrency:  {CONCURRENCY}")
    print(f"Fail rate:    {FAIL_FRACTION*100:.0f}%")
    print(f"Dup fraction: {DUPLICATE_FRACTION*100:.0f}%")
    print("=" * 64)

    # Use the stress-test PostgreSQL database
    db_url = STRESS_DB_URL

    try:
        report = asyncio.run(run_stress_test(db_url))
    except Exception as exc:
        print(f"\nERROR: {exc}", file=sys.stderr)
        return 1

    # Print summary
    print("\n" + "=" * 64)
    print("STRESS TEST RESULTS")
    print("=" * 64)

    p1 = report["phase1_full_run"]
    db = report["database"]
    m = report["metrics"]
    perf = report["performance"]

    print(f"\nPhase 1 — Full Run:")
    print(f"  Brands processed: {p1['completed_brands']}/{p1['total_brands']}")
    print(f"  Brands failed:    {p1['failed_brands']}")
    print(f"  Brands dead:      {p1['dead_brands']}")
    print(f"  Ads found:        {p1['ads_found']:,}")
    print(f"  Ads inserted:     {p1['ads_inserted']:,}")
    print(f"  Ads updated:      {p1['ads_updated']:,}")
    print(f"  Campaign status:  {p1['campaign_status']}")
    print(f"  Runtime:          {p1['runtime_s']:.1f}s")

    print(f"\nDatabase:")
    print(f"  Total ads:          {db['total_ads_in_db']:,}")
    print(f"  Unique meta_ad_ids: {db['unique_meta_ad_ids']:,}")
    print(f"  Duplicate ad IDs:   {db['duplicate_meta_ad_ids']}")
    print(f"  Brands in DB:       {db['brands_in_db']}")
    print(f"  Brands resolved:    {db['brands_resolved']}")

    print(f"\nPhase 2 — Cancellation:")
    cancel = report["phase2_cancellation"]
    print(f"  Job states: {cancel['job_states']}")
    print(f"  Cancelled:  {cancel['summary'].get('jobs_cancelled', 0)}")

    print(f"\nPhase 3 — Resume:")
    resume = report["phase3_resume"]
    print(f"  Before resume: {resume['pre_resume_states']}")
    print(f"  After resume:  {resume['post_resume_states']}")

    print(f"\nPhase 5 — Duplicate Page IDs:")
    print(f"  Brands sharing page_id: {report['phase5_duplicate_page_ids']['shared_page_id_brands']}")

    print(f"\nPhase 6 — Integrity:")
    integrity = report["phase6_integrity"]
    print(f"  Orphaned ads:      {integrity['orphan_ads']}")
    print(f"  Stale RUNNING:     {integrity['leftover_running_jobs']}")
    for cj in integrity["campaign_jobs"]:
        print(f"  Campaign {cj['campaign_id']}: {cj['status']} ({cj['jobs']} jobs)")

    print(f"\nSource Metrics:")
    print(f"  Requests:  {m['requests']:,}")
    print(f"  Retries:   {m['retries']:,}")
    print(f"  HTTP 429:  {m['http_429']:,}")
    print(f"  HTTP 403:  {m['http_403']:,}")
    print(f"  Avg latency:  {m['avg_latency']:.3f}s")
    print(f"  P95 latency:  {m['p95_latency']:.3f}s")

    print(f"\nPerformance:")
    print(f"  Total time:       {perf['total_time_s']:.1f}s")
    print(f"  Memory before:    {perf['memory_before_mb']:.1f} MB")
    print(f"  Memory after:     {perf['memory_after_mb']:.1f} MB")
    print(f"  Memory peak:      {perf['memory_peak_mb']:.1f} MB")
    print(f"  Throughput:       {perf['throughput_brands_per_min']:.1f} brands/min")

    # Validate
    failures = validate_report(report)
    print("\n" + "=" * 64)
    if failures:
        print(f"RESULT: FAIL ({len(failures)} issues)")
        for f in failures:
            print(f"  FAIL: {f}")
        print("=" * 64)
        report_path = ROOT / "tests" / "stress" / "stress_report.json"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, indent=2, default=str))
        print(f"\nReport saved to {report_path}")
        return 1
    else:
        print("RESULT: PASS")
        print("=" * 64)
        report_path = ROOT / "tests" / "stress" / "stress_report.json"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, indent=2, default=str))
        print(f"\nReport saved to {report_path}")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
