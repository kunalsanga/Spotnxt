#!/usr/bin/env python3
"""Meta Ads Intelligence Engine - Performance Benchmark Tool.

Measures the collection pipeline performance using fixtures (no live network).
Reports memory, CPU, DB operations, and throughput.

Usage:
    python scripts/benchmark_perf.py --brands 10
    python scripts/benchmark_perf.py --brands 100
    python scripts/benchmark_perf.py --brands 500
"""
from __future__ import annotations

import argparse
import asyncio
import gc
import json
import logging
import os
import sys
import time
from pathlib import Path

try:
    import resource
except ImportError:
    resource = None  # Windows

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.db.session import create_engine_and_sessionmaker, dispose_engine
from app.models import Ad, Brand, Campaign, MediaAsset, ScrapeJob
from app.normalization.ads import NormalizedAd
from app.services.ads import upsert_ads
from app.sources import create_source


def _get_peak_rss_mb() -> float:
    """Get peak RSS in MB (works on Windows and Unix)."""
    if resource is None:
        return _get_current_rss_mb()  # Windows fallback
    try:
        usage = resource.getrusage(resource.RUSAGE_SELF)
        if sys.platform == "win32":
            return usage.ru_maxrss / (1024 * 1024)
        else:
            return usage.ru_maxrss / 1024
    except Exception:
        return 0.0


def _get_current_rss_mb() -> float:
    """Get current RSS in MB (best-effort)."""
    try:
        if sys.platform == "win32":
            import ctypes
            kernel32 = ctypes.windll.kernel32
            class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("cb", ctypes.c_uint32),
                    ("dwPeakWorkingSetSize", ctypes.c_size_t),
                    ("dwWorkingSetSize", ctypes.c_size_t),
                    ("dwPagefileUsage", ctypes.c_size_t),
                    ("dwPeakPagefileUsage", ctypes.c_size_t),
                    ("dwPrivateUsage", ctypes.c_size_t),
                ]
            counters = PROCESS_MEMORY_COUNTERS()
            counters.cb = ctypes.sizeof(counters)
            kernel32.GetProcessMemoryInfo(
                kernel32.GetCurrentProcess(),
                ctypes.byref(counters),
                ctypes.sizeof(counters),
            )
            return counters.dwWorkingSetSize / (1024 * 1024)
        else:
            with open("/proc/self/status") as f:
                for line in f:
                    if line.startswith("VmRSS:"):
                        return int(line.split()[1]) / 1024
    except Exception:
        pass
    return 0.0


async def benchmark_upsert_throughput(
    session_factory: async_sessionmaker[AsyncSession],
    num_ads: int = 1000,
    batch_size: int = 25,
) -> dict:
    """Benchmark the upsert pipeline with synthetic ads."""
    gc.collect()
    rss_before = _get_current_rss_mb()

    # Generate synthetic ads
    ads = []
    for i in range(num_ads):
        ad = NormalizedAd(
            meta_ad_id=f"bench_{i:08d}",
            page_id="12345",
            page_name="Benchmark Brand",
            status="ACTIVE",
            primary_text=f"Benchmark ad text {i}. " * 10,
            headline=f"Benchmark Headline {i}",
            description=f"Description {i}",
            cta="SHOP_NOW",
            landing_url=f"https://example.com/product/{i}",
            landing_domain="example.com",
            platforms=["facebook", "instagram"],
            languages=["en"],
            image_urls=[f"https://example.com/img/{i}.jpg"],
            raw_data={"benchmark": True, "index": i, "data": "x" * 200},
        )
        ads.append(ad)

    # Benchmark: insert all as new
    insert_start = time.perf_counter()
    total_inserted = 0
    total_updated = 0
    db_time = 0.0
    for offset in range(0, num_ads, batch_size):
        batch = ads[offset : offset + batch_size]
        async with session_factory() as session:
            t = time.perf_counter()
            i, u = await upsert_ads(session, brand_id=1, campaign_id=1, ads=batch)
            await session.commit()
            db_time += time.perf_counter() - t
            total_inserted += i
            total_updated += u
    insert_time = time.perf_counter() - insert_start

    # Benchmark: upsert same ads (should be updates)
    upsert_start = time.perf_counter()
    for offset in range(0, num_ads, batch_size):
        batch = ads[offset : offset + batch_size]
        async with session_factory() as session:
            await upsert_ads(session, brand_id=1, campaign_id=1, ads=batch)
            await session.commit()
    upsert_time = time.perf_counter() - upsert_start

    gc.collect()
    rss_after = _get_current_rss_mb()

    # Cleanup: delete benchmark ads
    async with session_factory() as session:
        await session.execute(text("DELETE FROM ads WHERE meta_ad_id LIKE 'bench_%'"))
        await session.commit()

    return {
        "num_ads": num_ads,
        "batch_size": batch_size,
        "insert_time_s": round(insert_time, 3),
        "upsert_time_s": round(upsert_time, 3),
        "db_time_s": round(db_time, 3),
        "ads_per_sec_insert": round(num_ads / insert_time, 1) if insert_time > 0 else 0,
        "ads_per_sec_upsert": round(num_ads / upsert_time, 1) if upsert_time > 0 else 0,
        "total_inserted": total_inserted,
        "total_updated": total_updated,
        "rss_before_mb": round(rss_before, 1),
        "rss_after_mb": round(rss_after, 1),
        "rss_delta_mb": round(rss_after - rss_before, 1),
        "peak_rss_mb": round(_get_peak_rss_mb(), 1),
    }


async def benchmark_batch_sizes(
    session_factory: async_sessionmaker[AsyncSession],
    num_ads: int = 500,
) -> list[dict]:
    """Test different batch sizes to find the optimal one."""
    results = []
    for batch_size in [10, 25, 50, 100, 200]:
        r = await benchmark_upsert_throughput(session_factory, num_ads, batch_size)
        results.append(r)
        print(
            f"  batch={batch_size:>4d}: "
            f"insert={r['ads_per_sec_insert']:>8.1f} ads/s  "
            f"upsert={r['ads_per_sec_upsert']:>8.1f} ads/s  "
            f"rss_delta={r['rss_delta_mb']:>+.1f} MB"
        )
    return results


async def benchmark_fixture_collection(
    session_factory: async_sessionmaker[AsyncSession],
    num_brands: int,
) -> dict:
    """Benchmark the full collection pipeline using fixture source."""
    gc.collect()
    rss_start = _get_current_rss_mb()

    source = create_source("fixture", ads_per_page=8, pages_per_brand=3)

    # Create campaign
    from app.services.campaign_service import create_campaign, add_brands
    from app.schemas.campaign import CampaignCreate
    from app.schemas.brand import BrandIn
    from app.services.scrape_runner import ScrapeRunner

    async with session_factory() as session:
        campaign = await create_campaign(
            session, CampaignCreate(name=f"bench-{num_brands}", country="US")
        )
        campaign.total_brands = num_brands
        await session.commit()
        campaign_id = campaign.id

    # Add brands
    brand_names = [f"BenchmarkBrand_{i:04d}" for i in range(num_brands)]
    brand_ins = [BrandIn(name=n) for n in brand_names]
    async with session_factory() as session:
        brands_added, jobs_created = await add_brands(session, campaign_id, brand_ins)

    settings = get_settings()
    settings.max_concurrency = min(4, num_brands)

    runner = ScrapeRunner(source, session_factory, settings, max_concurrency=settings.max_concurrency)

    # Run
    start = time.perf_counter()
    summary = await runner.run_campaign(campaign_id, max_jobs=num_brands, mark_campaign=True)
    runtime = time.perf_counter() - start

    gc.collect()
    rss_end = _get_current_rss_mb()

    # Count DB state
    async with session_factory() as session:
        ads_count = int((await session.execute(select(func.count()).select_from(Ad))).scalar_one())
        brands_count = int((await session.execute(select(func.count()).select_from(Brand))).scalar_one())

    metrics = source.metrics()

    # Cleanup
    await source.close()

    return {
        "num_brands": num_brands,
        "runtime_s": round(runtime, 2),
        "brands_per_min": round(num_brands / (runtime / 60), 1) if runtime > 0 else 0,
        "ads_found": summary.get("ads_found", 0),
        "ads_inserted": summary.get("ads_inserted", 0),
        "ads_updated": summary.get("ads_updated", 0),
        "jobs_completed": summary.get("jobs_completed", 0),
        "jobs_failed": summary.get("jobs_failed", 0),
        "requests": metrics.requests,
        "http_403": metrics.http_403,
        "http_429": metrics.http_429,
        "retries": metrics.retries,
        "avg_latency_s": round(metrics.avg_latency(), 3) if metrics.avg_latency() else 0,
        "p95_latency_s": round(metrics.p95_latency(), 3) if metrics.p95_latency() else 0,
        "rss_start_mb": round(rss_start, 1),
        "rss_end_mb": round(rss_end, 1),
        "rss_delta_mb": round(rss_end - rss_start, 1),
        "peak_rss_mb": round(_get_peak_rss_mb(), 1),
        "db_ads_total": ads_count,
        "db_brands_total": brands_count,
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description="Performance benchmark")
    parser.add_argument("--brands", type=int, default=10, help="Number of brands for fixture benchmark")
    parser.add_argument("--batch-test", action="store_true", help="Run batch size optimization test")
    parser.add_argument("--upsert-test", type=int, default=None, help="Run upsert throughput test with N ads")
    args = parser.parse_args()

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")

    engine, session_factory = create_engine_and_sessionmaker()
    try:
        print("=" * 64)
        print("META ADS INTELLIGENCE - PERFORMANCE BENCHMARK")
        print("=" * 64)
        print()

        # 1. Upsert throughput benchmark
        num_ads = args.upsert_test or 500
        print(f"[1] UPSERT THROUGHPUT ({num_ads} synthetic ads)")
        print("-" * 64)
        result = await benchmark_upsert_throughput(session_factory, num_ads)
        print(f"  Insert: {result['ads_per_sec_insert']} ads/s ({result['insert_time_s']}s)")
        print(f"  Upsert: {result['ads_per_sec_upsert']} ads/s ({result['upsert_time_s']}s)")
        print(f"  DB time: {result['db_time_s']}s")
        print(f"  RSS delta: {result['rss_delta_mb']:+.1f} MB")
        print()

        # 2. Batch size test
        if args.batch_test:
            print("[2] BATCH SIZE OPTIMIZATION")
            print("-" * 64)
            batch_results = await benchmark_batch_sizes(session_factory, num_ads)
            best = max(batch_results, key=lambda r: r["ads_per_sec_insert"])
            print(f"\n  Optimal batch size: {best['batch_size']} ({best['ads_per_sec_insert']} ads/s)")
            print()

        # 3. Fixture collection benchmark
        print(f"[3] FIXTURE COLLECTION ({args.brands} brands)")
        print("-" * 64)
        result = await benchmark_fixture_collection(session_factory, args.brands)
        print(f"  Brands: {result['num_brands']}")
        print(f"  Runtime: {result['runtime_s']}s")
        print(f"  Throughput: {result['brands_per_min']} brands/min")
        print(f"  Ads found: {result['ads_found']}")
        print(f"  Ads inserted: {result['ads_inserted']}")
        print(f"  Jobs completed: {result['jobs_completed']}")
        print(f"  Requests: {result['requests']}")
        print(f"  HTTP 403: {result['http_403']}")
        print(f"  HTTP 429: {result['http_429']}")
        print(f"  RSS delta: {result['rss_delta_mb']:+.1f} MB")
        print(f"  Peak RSS: {result['peak_rss_mb']} MB")
        print()

        # 4. Projection
        if result["brands_per_min"] > 0:
            est_8000 = 8000 / result["brands_per_min"]
            est_hours = est_8000 / 60
            print("[4] 8,000-BRAND PROJECTION (fixture mode)")
            print("-" * 64)
            print(f"  Measured: {result['brands_per_min']} brands/min")
            print(f"  Estimated 8,000 runtime: {est_8000:.0f} min ({est_hours:.1f} hours)")
            print(f"  Note: Live mode will be SLOWER due to network latency + rate limiting")
            print()

        # Save report
        report = {
            "upsert_throughput": result if not args.batch_test else batch_results,
            "fixture_collection": result,
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        Path("reports").mkdir(exist_ok=True)
        report_path = f"reports/benchmark_{args.brands}_brands.json"
        Path(report_path).write_text(json.dumps(report, indent=2, default=str))
        print(f"Report saved to {report_path}")
        print("=" * 64)

    finally:
        await dispose_engine()


if __name__ == "__main__":
    asyncio.run(main())
