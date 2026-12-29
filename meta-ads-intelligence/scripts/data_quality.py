#!/usr/bin/env python3
"""Meta Ads Intelligence Engine - Data Quality Report.

Reports field population percentages for the collected dataset,
with optional source filtering, plus brand validation / D2C sections
and URL integrity counts (TASKS 5/13).

Usage:
    python scripts/data_quality.py                 # all data
    python scripts/data_quality.py --source live   # live data only
    python scripts/data_quality.py --source fixture # fixture data only
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import func, select

from app.db.session import create_engine_and_sessionmaker, dispose_engine
from app.models import Ad, Brand


async def data_quality_report(source_filter: str | None = None) -> None:
    engine, session_factory = create_engine_and_sessionmaker()
    try:
        async with session_factory() as session:
            base_query = select(func.count()).select_from(Ad)
            if source_filter:
                base_query = base_query.where(Ad.data_source == source_filter)
            total_q = await session.execute(base_query)
            total = int(total_q.scalar_one())

            if total == 0:
                label = f" ({source_filter} source)" if source_filter else ""
                print(f"No ads in database{label}. Run collection first.")
                return

            # Fields to check with "source-limited" annotation for known unavailable fields
            fields = [
                ("meta_ad_id", Ad.meta_ad_id.isnot(None) & (Ad.meta_ad_id != ""), False),
                ("page_id", Ad.page_id.isnot(None) & (Ad.page_id != ""), False),
                ("page_name", Ad.page_name.isnot(None) & (Ad.page_name != ""), False),
                ("primary_text", Ad.primary_text.isnot(None) & (Ad.primary_text != ""), False),
                ("headline", Ad.headline.isnot(None) & (Ad.headline != ""), False),
                ("description", Ad.description.isnot(None) & (Ad.description != ""), False),
                ("cta", Ad.cta.isnot(None) & (Ad.cta != ""), False),
                ("landing_url", Ad.landing_url.isnot(None) & (Ad.landing_url != ""), False),
                ("ad_library_url", Ad.ad_library_url.isnot(None) & (Ad.ad_library_url != ""), False),
                ("image_url", Ad.image_url.isnot(None) & (Ad.image_url != ""), False),
                ("video_url", Ad.video_url.isnot(None) & (Ad.video_url != ""), False),
                ("start_date", Ad.started_date.isnot(None), False),
                ("end_date", Ad.ended_date.isnot(None), True),  # source-limited
                ("platforms", Ad.platforms.isnot(None), False),
                ("languages", Ad.languages.isnot(None), False),
                ("spend_lower", Ad.spend_lower.isnot(None), True),  # source-limited
                ("impressions_lower", Ad.impressions_lower.isnot(None), True),  # source-limited
                ("currency", Ad.currency.isnot(None) & (Ad.currency != ""), True),  # source-limited
            ]

            results: list[tuple[str, int, float, bool]] = []
            for name, condition, source_limited in fields:
                q = select(func.count()).select_from(Ad).where(condition)
                if source_filter:
                    q = q.where(Ad.data_source == source_filter)
                count_q = await session.execute(q)
                count = int(count_q.scalar_one())
                pct = round(count / total * 100, 1)
                results.append((name, count, pct, source_limited))

            # --- URL integrity (TASK 5) ---
            def _scoped(q):
                return q.where(Ad.data_source == source_filter) if source_filter else q

            ad_lib_missing = int((
                await session.execute(
                    _scoped(select(func.count()).select_from(Ad).where(
                        Ad.ad_library_url.is_(None) | (Ad.ad_library_url == "")
                    ))
                )
            ).scalar_one())
            ad_lib_malformed = int((
                await session.execute(
                    _scoped(select(func.count()).select_from(Ad).where(
                        Ad.ad_library_url.is_not(None)
                        & (Ad.ad_library_url != "")
                        & Ad.ad_library_url.not_like("%facebook.com/ads/library%")
                        & Ad.ad_library_url.not_like("%facebook.com/adarchive%")
                    ))
                )
            ).scalar_one())
            landing_missing = int((
                await session.execute(
                    _scoped(select(func.count()).select_from(Ad).where(
                        Ad.landing_url.is_(None) | (Ad.landing_url == "")
                    ))
                )
            ).scalar_one())
            landing_malformed = int((
                await session.execute(
                    _scoped(select(func.count()).select_from(Ad).where(
                        Ad.landing_url.is_not(None)
                        & (Ad.landing_url != "")
                        & Ad.landing_url.not_like("http%")
                    ))
                )
            ).scalar_one())

            # --- Brand validation + D2C (TASKS 1/2) ---
            brand_total = int((
                await session.execute(select(func.count()).select_from(Brand))
            ).scalar_one())

            async def _brand_count(column, value=None, notnull=False) -> int:
                q = select(func.count()).select_from(Brand)
                if notnull:
                    q = q.where(column.is_not(None) & (column != ""))
                elif value is not None:
                    q = q.where(column == value)
                return int((await session.execute(q)).scalar_one())

            confirmed = await _brand_count(Brand.brand_verification_status, "CONFIRMED")
            review = await _brand_count(Brand.brand_verification_status, "REVIEW")
            rejected = await _brand_count(Brand.brand_verification_status, "REJECTED")
            d2c = await _brand_count(Brand.d2c_status, "D2C") + await _brand_count(
                Brand.d2c_status, "CONSUMER_BRAND"
            )
            outcome_rows = await session.execute(
                select(Brand.outcome, func.count()).where(Brand.outcome.is_not(None)).group_by(Brand.outcome)
            )
            outcomes = {str(v): int(n) for v, n in outcome_rows.all()}

    finally:
        await dispose_engine()

    label = f" ({source_filter} data)" if source_filter else " (all data)"
    print()
    print("=" * 64)
    print(f"META ADS DATA QUALITY REPORT{label}")
    print(f"Total ads: {total:,}")
    print("=" * 64)
    print()
    print(f"  {'Field':<25s} {'Populated':>12s} {'Percent':>10s}  Note")
    print("  " + "-" * 62)
    for name, count, pct, source_limited in results:
        note = " (source-limited)" if source_limited and pct < 50 else ""
        print(f"  {name:<25s} {count:>12,} {pct:>9.1f}%{note}")
    print()
    print("  Note: 'source-limited' means Meta's Ad Library API may not")
    print("  provide this field for commercial ads. Low percentages are")
    print("  expected and do NOT indicate a collection bug.")
    print()

    # --- URL integrity section ---
    print("-" * 64)
    print("URL INTEGRITY")
    print("-" * 64)
    print(f"  ad_library_url missing:    {ad_lib_missing:>10,}  ({ad_lib_missing / total:.1%})")
    print(f"  ad_library_url malformed:  {ad_lib_malformed:>10,}  ({ad_lib_malformed / total:.1%})")
    print(f"  landing_url missing:       {landing_missing:>10,}  ({landing_missing / total:.1%})")
    print(f"  landing_url malformed:     {landing_malformed:>10,}  ({landing_malformed / total:.1%})")
    print("  Note: landing_url is optional - Meta does not always expose it.")
    print()

    # --- Brand validation section ---
    print("-" * 64)
    print("BRAND VALIDATION + D2C QUALIFICATION")
    print("-" * 64)
    if brand_total == 0:
        print("  No brands in database.")
    else:
        bdenom = max(1, brand_total)
        print(f"  Brands total:              {brand_total:>10,}")
        print(f"  Verified CONFIRMED:        {confirmed:>10,}  ({confirmed / bdenom:.1%})")
        print(f"  Verified REVIEW:           {review:>10,}  ({review / bdenom:.1%})")
        print(f"  Verified REJECTED:         {rejected:>10,}  ({rejected / bdenom:.1%})")
        print(f"  D2C / consumer:            {d2c:>10,}  ({d2c / bdenom:.1%})")
        if outcomes:
            print("  Outcomes:")
            for outcome_value in sorted(outcomes):
                n = outcomes[outcome_value]
                print(f"    {outcome_value:<22s} {n:>10,}  ({n / bdenom:.1%})")
    print()
    print("=" * 64)


def main() -> int:
    parser = argparse.ArgumentParser(description="Data quality report")
    parser.add_argument(
        "--source", type=str, choices=["live", "fixture", "all"],
        default="live", help="Filter by data source (default: live)"
    )
    args = parser.parse_args()
    source_filter = args.source if args.source != "all" else None
    asyncio.run(data_quality_report(source_filter))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
