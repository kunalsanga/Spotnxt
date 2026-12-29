#!/usr/bin/env python3
"""Meta Ads Intelligence Engine - Dataset Inspector CLI.

Browse collected brand data from the PostgreSQL database.

Usage:
    python scripts/inspect_dataset.py --brand Nike
    python scripts/inspect_dataset.py --brand "Nike" --source live
    python scripts/inspect_dataset.py --brand-id 1
    python scripts/inspect_dataset.py --list-brands
    python scripts/inspect_dataset.py --list-brands --source live --limit 50
    python scripts/inspect_dataset.py --list-brands --source fixture --limit 20
    python scripts/inspect_dataset.py --ad-id 123456789
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import func, select

from app.db.session import create_engine_and_sessionmaker, dispose_engine
from app.models import Ad, Brand, MediaAsset, ScrapeJob


async def inspect(args: argparse.Namespace) -> None:
    engine, session_factory = create_engine_and_sessionmaker()
    try:
        if args.list_brands:
            await _list_brands(session_factory, args)
        elif args.brand:
            await _inspect_brand_by_name(session_factory, args.brand, args.source)
        elif args.brand_id:
            await _inspect_brand_by_id(session_factory, args.brand_id)
        elif args.ad_id:
            await _inspect_ad(session_factory, args.ad_id)
        else:
            print("Specify --brand, --brand-id, --ad-id, or --list-brands")
    finally:
        await dispose_engine()


async def _list_brands(session_factory, args: argparse.Namespace) -> None:
    query = select(Brand)
    count_query = select(func.count()).select_from(Brand)

    if args.source and args.source != "all":
        query = query.where(Brand.data_source == args.source)
        count_query = count_query.where(Brand.data_source == args.source)

    total_q = await session_factory().execute(count_query)  # type: ignore
    # Actually we need to use the session properly
    async with session_factory() as session:
        total_q = await session.execute(count_query)
        total = int(total_q.scalar_one())

        query = query.order_by(Brand.id)
        if args.offset:
            query = query.offset(args.offset)
        query = query.limit(args.limit or 100)

        result = await session.execute(query)
        brands = result.scalars().all()

    source_label = f" ({args.source})" if args.source else ""
    print()
    print(f"{'ID':>6s}  {'Name':<30s}  {'Page ID':<16s}  {'Status':<12s}  {'Source':<10s}  {'Ads':>6s}")
    print("-" * 90)
    for b in brands:
        ds = b.data_source or "?"
        print(f"{b.id:>6d}  {b.name:<30s}  {str(b.page_id or ''):<16s}  {b.status:<12s}  {ds:<10s}  {b.ads_found:>6d}")
    print()
    print(f"Showing {len(brands)} of {total} brands{source_label}")


async def _inspect_brand_by_name(session_factory, name: str, source: str | None = None) -> None:
    async with session_factory() as session:
        query = select(Brand).where(Brand.name.ilike(f"%{name}%"))
        if source and source != "all":
            query = query.where(Brand.data_source == source)
        query = query.limit(5)
        result = await session.execute(query)
        brands = result.scalars().all()

    if not brands:
        print(f"No brand found matching '{name}'" + (f" (source={source})" if source else ""))
        return

    for brand in brands:
        await _print_brand_detail(session_factory, brand)


async def _inspect_brand_by_id(session_factory, brand_id: int) -> None:
    async with session_factory() as session:
        brand = await session.get(Brand, brand_id)
    if not brand:
        print(f"Brand {brand_id} not found")
        return
    await _print_brand_detail(session_factory, brand)


async def _print_brand_detail(session_factory, brand) -> None:
    print()
    print("=" * 64)
    print(f"{brand.name.upper()}")
    print("=" * 64)
    print()
    print("Brand:")
    print(f"  ID:                {brand.id}")
    print(f"  Name:              {brand.name}")
    print(f"  Normalized Name:   {brand.normalized_name or ''}")
    print(f"  Status:            {brand.status}")
    print(f"  Data Source:       {brand.data_source or 'unknown'}")
    print()
    print("Page:")
    print(f"  Name:              {brand.page_name or ''}")
    print(f"  ID:                {brand.page_id or ''}")
    print(f"  URL:               {brand.page_url or ''}")
    print(f"  Resolution:        {brand.resolution_status or ''}")
    if brand.resolution_score is not None:
        print(f"  Resolution Score:  {brand.resolution_score:.2f}")
    if brand.resolution_reason:
        print(f"  Resolution Reason: {brand.resolution_reason}")
    if brand.resolution_error:
        print(f"  Resolution Error:  {brand.resolution_error[:200]}")
    print()

    async with session_factory() as session:
        ads_total_q = await session.execute(
            select(func.count()).select_from(Ad).where(Ad.brand_id == brand.id)
        )
        ads_total = int(ads_total_q.scalar_one())

        ads_active_q = await session.execute(
            select(func.count()).select_from(Ad).where(
                Ad.brand_id == brand.id, Ad.status == "ACTIVE"
            )
        )
        ads_active = int(ads_active_q.scalar_one())

        print("Ads:")
        print(f"  Total: {ads_total}")
        print(f"  Active: {ads_active}")
        print()

        if ads_total > 0:
            ads_result = await session.execute(
                select(Ad).where(Ad.brand_id == brand.id)
                .order_by(Ad.id).limit(10)
            )
            ads = ads_result.scalars().all()

            print("-" * 64)
            for ad in ads:
                print(f"AD: {ad.meta_ad_id}")
                print(f"Status: {ad.status or 'UNKNOWN'}")
                if ad.primary_text:
                    text_preview = ad.primary_text[:150] + ("..." if len(ad.primary_text) > 150 else "")
                    print(f"Primary Text: {text_preview}")
                if ad.headline:
                    print(f"Headline: {ad.headline}")
                if ad.cta:
                    print(f"CTA: {ad.cta}")
                if ad.platforms:
                    print(f"Platforms: {', '.join(ad.platforms)}")
                if ad.started_date:
                    print(f"Started: {ad.started_date}")
                if ad.landing_url:
                    url_preview = ad.landing_url[:80] + ("..." if len(ad.landing_url) > 80 else "")
                    print(f"Landing URL: {url_preview}")
                print("-" * 64)

            if ads_total > 10:
                print(f"\n... and {ads_total - 10} more ads")


async def _inspect_ad(session_factory, meta_ad_id: str) -> None:
    async with session_factory() as session:
        result = await session.execute(
            select(Ad).where(Ad.meta_ad_id == meta_ad_id)
        )
        ad = result.scalar_one_or_none()

    if not ad:
        print(f"Ad '{meta_ad_id}' not found")
        return

    print()
    print("=" * 64)
    print(f"AD: {ad.meta_ad_id}")
    print("=" * 64)
    print()
    print(f"Status:       {ad.status or 'UNKNOWN'}")
    print(f"Brand ID:     {ad.brand_id}")
    print(f"Page ID:      {ad.page_id or ''}")
    print(f"Page Name:    {ad.page_name or ''}")
    print(f"Data Source:  {ad.data_source or 'unknown'}")
    print(f"Ad Library:   {ad.ad_library_url or ''}")
    print()
    if ad.primary_text:
        print("Primary Text:")
        print(f"  {ad.primary_text[:500]}")
        print()
    if ad.headline:
        print(f"Headline:     {ad.headline}")
    if ad.description:
        print(f"Description:  {ad.description}")
    if ad.cta:
        print(f"CTA:          {ad.cta}")
    print()
    if ad.landing_url:
        print(f"Landing URL:  {ad.landing_url}")
    if ad.image_url:
        print(f"Image URL:    {ad.image_url[:100]}...")
    if ad.video_url:
        print(f"Video URL:    {ad.video_url[:100]}...")
    print()
    if ad.platforms:
        print(f"Platforms:    {', '.join(ad.platforms)}")
    if ad.languages:
        print(f"Languages:    {', '.join(ad.languages)}")
    if ad.started_date:
        print(f"Started:      {ad.started_date}")
    if ad.ended_date:
        print(f"Ended:        {ad.ended_date}")
    if ad.spend_lower:
        print(f"Spend:        ${ad.spend_lower} - ${ad.spend_upper or '?'}")
    if ad.impressions_lower:
        print(f"Impressions:  {ad.impressions_lower:,} - {ad.impressions_upper:,}" if ad.impressions_upper else f"Impressions:  {ad.impressions_lower:,}+")
    print()
    print(f"First seen:   {ad.first_seen_at}")
    print(f"Last seen:    {ad.last_seen_at}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect Meta Ads dataset")
    parser.add_argument("--brand", type=str, help="Brand name (partial match)")
    parser.add_argument("--brand-id", type=int, help="Brand ID")
    parser.add_argument("--ad-id", type=str, help="Meta Ad ID")
    parser.add_argument("--list-brands", action="store_true", help="List all brands")
    parser.add_argument("--source", type=str, choices=["live", "fixture", "all"], default="live", help="Filter by data source (default: live)")
    parser.add_argument("--limit", type=int, default=100, help="Max brands to list (default: 100)")
    parser.add_argument("--offset", type=int, default=0, help="Offset for brand listing")
    args = parser.parse_args()
    asyncio.run(inspect(args))
    return 0


if __name__ == "__main__":
    import asyncio
    raise SystemExit(main())
