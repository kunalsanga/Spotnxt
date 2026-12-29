#!/usr/bin/env python3
"""Meta Ads Intelligence Engine - Dataset Verification Script.

Queries PostgreSQL and prints a comprehensive summary of the collected dataset.

Usage:
    python scripts/verify_dataset.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import func, select

from app.db.session import create_engine_and_sessionmaker, dispose_engine
from app.models import Ad, Brand, Campaign, MediaAsset, ScrapeJob


async def verify() -> None:
    engine, session_factory = create_engine_and_sessionmaker()
    try:
        async with session_factory() as session:
            # --- Brands ---
            q = await session.execute(select(func.count()).select_from(Brand))
            brands_total = int(q.scalar_one())

            q = await session.execute(
                select(func.count()).select_from(Brand).where(Brand.page_id.is_not(None))
            )
            brands_resolved = int(q.scalar_one())

            q = await session.execute(
                select(func.count()).select_from(Brand).where(Brand.status == "FAILED")
            )
            brands_failed = int(q.scalar_one())

            q = await session.execute(
                select(func.count()).select_from(Brand).where(Brand.data_source == "live")
            )
            brands_live = int(q.scalar_one())

            q = await session.execute(
                select(func.count()).select_from(Brand).where(Brand.data_source == "fixture")
            )
            brands_fixture = int(q.scalar_one())

            q = await session.execute(
                select(func.count()).select_from(Brand).where(
                    Brand.resolution_status == "rejected_low_confidence"
                )
            )
            brands_rejected = int(q.scalar_one())

            # --- Ads ---
            q = await session.execute(select(func.count()).select_from(Ad))
            ads_total = int(q.scalar_one())

            q = await session.execute(
                select(func.count(func.distinct(Ad.meta_ad_id)))
            )
            ads_unique_ids = int(q.scalar_one())

            q = await session.execute(
                select(func.count()).select_from(Ad).where(Ad.data_source == "live")
            )
            ads_live = int(q.scalar_one())

            q = await session.execute(
                select(func.count()).select_from(Ad).where(Ad.data_source == "fixture")
            )
            ads_fixture = int(q.scalar_one())

            q = await session.execute(
                select(func.count()).select_from(Ad).where(
                    Ad.data_source.notin_(["live", "fixture"])
                )
            )
            ads_unknown = int(q.scalar_one())

            # --- Ads with images / videos ---
            q = await session.execute(
                select(func.count()).select_from(Ad).where(Ad.image_url.is_not(None))
            )
            ads_with_image = int(q.scalar_one())

            q = await session.execute(
                select(func.count()).select_from(Ad).where(Ad.video_url.is_not(None))
            )
            ads_with_video = int(q.scalar_one())

            # --- Media ---
            q = await session.execute(select(func.count()).select_from(MediaAsset))
            media_total = int(q.scalar_one())

            q = await session.execute(
                select(func.count()).select_from(MediaAsset).where(
                    MediaAsset.download_status == "COMPLETED"
                )
            )
            media_downloaded = int(q.scalar_one())

            q = await session.execute(
                select(func.count()).select_from(MediaAsset).where(
                    MediaAsset.download_status == "FAILED"
                )
            )
            media_failed = int(q.scalar_one())

            q = await session.execute(
                select(func.count(func.distinct(MediaAsset.sha256))).where(
                    MediaAsset.sha256.is_not(None), MediaAsset.sha256 != ""
                )
            )
            creatives_total = int(q.scalar_one())

            # --- Campaigns ---
            q = await session.execute(select(func.count()).select_from(Campaign))
            campaigns_total = int(q.scalar_one())

            q = await session.execute(
                select(func.count()).select_from(Campaign).where(
                    Campaign.status == "COMPLETED"
                )
            )
            campaigns_completed = int(q.scalar_one())

            # --- Jobs ---
            q = await session.execute(
                select(func.count()).select_from(ScrapeJob).where(
                    ScrapeJob.status == "COMPLETED"
                )
            )
            jobs_completed = int(q.scalar_one())

            q = await session.execute(
                select(func.count()).select_from(ScrapeJob).where(
                    ScrapeJob.status.in_(["FAILED", "DEAD"])
                )
            )
            jobs_failed = int(q.scalar_one())

            # --- Duplicate page_ids (multiple brands sharing one Meta page) ---
            q = await session.execute(
                select(Brand.page_id, func.count().label("cnt"))
                .where(Brand.page_id.is_not(None))
                .group_by(Brand.page_id)
                .having(func.count() > 1)
                .order_by(func.count().desc())
                .limit(20)
            )
            duplicate_pages = q.all()

            # --- Suspicious brand resolutions ---
            q = await session.execute(
                select(Brand.name, Brand.page_name, Brand.resolution_score).where(
                    Brand.resolution_score.is_not(None),
                    Brand.resolution_score < 0.8,
                    Brand.resolution_status == "resolved",
                ).order_by(Brand.resolution_score).limit(20)
            )
            suspicious = q.all()

            # --- Field completeness (live ads only) ---
            if ads_live > 0:
                field_checks = [
                    ("primary_text", Ad.primary_text.is_not(None) & (Ad.primary_text != "")),
                    ("headline", Ad.headline.is_not(None) & (Ad.headline != "")),
                    ("cta", Ad.cta.is_not(None) & (Ad.cta != "")),
                    ("landing_url", Ad.landing_url.is_not(None) & (Ad.landing_url != "")),
                    ("image_url", Ad.image_url.is_not(None) & (Ad.image_url != "")),
                    ("video_url", Ad.video_url.is_not(None) & (Ad.video_url != "")),
                    ("platforms", Ad.platforms.is_not(None)),
                    ("languages", Ad.languages.is_not(None)),
                    ("spend_lower", Ad.spend_lower.is_not(None)),
                    ("impressions_lower", Ad.impressions_lower.is_not(None)),
                ]
                field_completeness: list[tuple[str, int, float]] = []
                for fname, condition in field_checks:
                    q = await session.execute(
                        select(func.count()).select_from(Ad).where(
                            Ad.data_source == "live", condition
                        )
                    )
                    count = int(q.scalar_one())
                    pct = round(count / ads_live * 100, 1)
                    field_completeness.append((fname, count, pct))
            else:
                field_completeness = []

    finally:
        await dispose_engine()

    # --- Print Report ---
    print()
    print("=" * 64)
    print("META ADS DATASET VERIFICATION")
    print("=" * 64)

    print()
    print("Brands:")
    print(f"  Total:              {brands_total:,}")
    print(f"  Live:               {brands_live:,}")
    print(f"  Fixture:            {brands_fixture:,}")
    print(f"  Resolved:           {brands_resolved:,}")
    print(f"  Failed:             {brands_failed:,}")
    print(f"  Rejected:           {brands_rejected:,}")

    print()
    print("Ads:")
    print(f"  Total rows:         {ads_total:,}")
    print(f"  Unique Meta IDs:    {ads_unique_ids:,}")
    print(f"  Duplicate IDs:      {ads_total - ads_unique_ids:,}")
    print(f"  Live:               {ads_live:,}")
    print(f"  Fixture:            {ads_fixture:,}")
    print(f"  Unknown/legacy:     {ads_unknown:,}")
    print(f"  With image:         {ads_with_image:,}")
    print(f"  With video:         {ads_with_video:,}")

    print()
    print("Creatives:")
    print(f"  Unique SHA256:      {creatives_total:,}")

    print()
    print("Media:")
    print(f"  Media assets:       {media_total:,}")
    print(f"  Downloaded:         {media_downloaded:,}")
    print(f"  Failed:             {media_failed:,}")

    print()
    print("Campaigns:")
    print(f"  Total:              {campaigns_total:,}")
    print(f"  Completed:          {campaigns_completed:,}")

    print()
    print("Jobs:")
    print(f"  Completed:          {jobs_completed:,}")
    print(f"  Failed:             {jobs_failed:,}")

    if field_completeness:
        print()
        print("Live Data Field Completeness:")
        print(f"  {'Field':<25s} {'Populated':>12s} {'Percent':>10s}")
        print("  " + "-" * 50)
        for fname, count, pct in field_completeness:
            print(f"  {fname:<25s} {count:>12,} {pct:>9.1f}%")

    if duplicate_pages:
        print()
        print("Duplicate Page IDs (multiple brands share one Meta page):")
        for page_id, cnt in duplicate_pages:
            print(f"  page_id={page_id}: {cnt} brands")

    if suspicious:
        print()
        print("Suspicious Brand Resolutions (score < 0.8):")
        for name, page_name, score in suspicious:
            print(f"  {name} -> {page_name} (score={score:.2f})")

    print()
    print("=" * 64)


if __name__ == "__main__":
    import asyncio
    asyncio.run(verify())
