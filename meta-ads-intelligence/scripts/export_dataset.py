#!/usr/bin/env python3
"""Meta Ads Intelligence Engine - Dataset Export.

Exports brands, ads, creatives, and media assets from PostgreSQL to CSV/JSONL.

Usage:
    python scripts/export_dataset.py --output exports/
    python scripts/export_dataset.py --output exports/ --format jsonl
    python scripts/export_dataset.py --output exports/ --campaign-id 1
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import sys
from datetime import date, datetime
from pathlib import Path
from decimal import Decimal

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import func, select

from app.db.session import create_engine_and_sessionmaker, dispose_engine
from app.models import Ad, Brand, Campaign, MediaAsset


def _json_serial(obj):
    """JSON serializer for objects not serializable by default json code."""
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if isinstance(obj, Decimal):
        return float(obj)
    if isinstance(obj, bytes):
        return obj.decode("utf-8", errors="replace")
    return str(obj)


async def export(args: argparse.Namespace) -> None:
    engine, session_factory = create_engine_and_sessionmaker()
    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)

    fmt = args.format
    ext = ".jsonl" if fmt == "jsonl" else ".csv"
    # Data source filter: default to live-only for production exports
    ds_filter = args.data_source

    try:
        async with session_factory() as session:
            # Export brands
            brand_query = select(Brand)
            if ds_filter and ds_filter != "all":
                brand_query = brand_query.where(Brand.data_source == ds_filter)
            if args.campaign_id:
                from app.models import ScrapeJob
                brand_ids_q = await session.execute(
                    select(ScrapeJob.brand_id).where(ScrapeJob.campaign_id == args.campaign_id).distinct()
                )
                brand_ids = [row[0] for row in brand_ids_q.all()]
                if brand_ids:
                    brand_query = brand_query.where(Brand.id.in_(brand_ids))

            brands_result = await session.execute(brand_query.order_by(Brand.id))
            brands = brands_result.scalars().all()
            _export_brands(brands, output_dir / f"brands{ext}", fmt)
            print(f"Exported {len(brands)} brands")

            # Export ads
            ad_query = select(Ad)
            if ds_filter and ds_filter != "all":
                ad_query = ad_query.where(Ad.data_source == ds_filter)
            if args.campaign_id:
                ad_query = ad_query.where(Ad.campaign_id == args.campaign_id)
            ads_result = await session.execute(ad_query.order_by(Ad.id))
            ads = ads_result.scalars().all()
            _export_ads(ads, output_dir / f"ads{ext}", fmt)
            print(f"Exported {len(ads)} ads")

            # Export media assets
            media_query = select(MediaAsset)
            if ds_filter and ds_filter != "all":
                media_query = media_query.join(Ad, MediaAsset.ad_id == Ad.id).where(Ad.data_source == ds_filter)
            if args.campaign_id:
                ad_ids = [a.id for a in ads]
                if ad_ids:
                    media_query = media_query.where(MediaAsset.ad_id.in_(ad_ids))
            media_result = await session.execute(media_query.order_by(MediaAsset.id))
            media = media_result.scalars().all()
            _export_media(media, output_dir / f"media_assets{ext}", fmt)
            print(f"Exported {len(media)} media assets")

    finally:
        await dispose_engine()


def _export_brands(brands, path: Path, fmt: str) -> None:
    if fmt == "jsonl":
        with open(path, "w", encoding="utf-8") as f:
            for b in brands:
                f.write(json.dumps({
                    "id": b.id, "name": b.name, "normalized_name": b.normalized_name,
                    "page_id": b.page_id, "page_name": b.page_name, "page_url": b.page_url,
                    "country": b.country, "category": b.category, "status": b.status,
                    "resolution_status": b.resolution_status, "ads_found": b.ads_found,
                    "created_at": b.created_at, "updated_at": b.updated_at,
                }, default=_json_serial) + "\n")
    else:
        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["id", "name", "page_id", "page_name", "page_url", "status", "resolution_status", "ads_found"])
            for b in brands:
                writer.writerow([b.id, b.name, b.page_id, b.page_name, b.page_url, b.status, b.resolution_status, b.ads_found])


def _export_ads(ads, path: Path, fmt: str) -> None:
    if fmt == "jsonl":
        with open(path, "w", encoding="utf-8") as f:
            for a in ads:
                f.write(json.dumps({
                    "id": a.id, "meta_ad_id": a.meta_ad_id, "brand_id": a.brand_id,
                    "page_id": a.page_id, "page_name": a.page_name, "status": a.status,
                    "primary_text": a.primary_text, "headline": a.headline,
                    "description": a.description, "cta": a.cta,
                    "landing_url": a.landing_url, "image_url": a.image_url,
                    "video_url": a.video_url, "ad_library_url": a.ad_library_url,
                    "started_date": a.started_date, "ended_date": a.ended_date,
                    "platforms": a.platforms, "languages": a.languages,
                    "country": a.country, "currency": a.currency,
                    "spend_lower": float(a.spend_lower) if a.spend_lower else None,
                    "spend_upper": float(a.spend_upper) if a.spend_upper else None,
                    "impressions_lower": a.impressions_lower, "impressions_upper": a.impressions_upper,
                    "first_seen_at": a.first_seen_at, "last_seen_at": a.last_seen_at,
                }, default=_json_serial) + "\n")
    else:
        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow([
                "id", "meta_ad_id", "brand_id", "page_id", "page_name", "status",
                "primary_text", "headline", "description", "cta", "landing_url",
                "image_url", "video_url", "ad_library_url",
                "started_date", "ended_date", "platforms", "languages", "currency",
                "spend_lower", "spend_upper", "impressions_lower", "impressions_upper",
            ])
            for a in ads:
                writer.writerow([
                    a.id, a.meta_ad_id, a.brand_id, a.page_id, a.page_name, a.status,
                    a.primary_text, a.headline, a.description, a.cta, a.landing_url,
                    a.image_url, a.video_url, a.ad_library_url,
                    a.started_date, a.ended_date,
                    "|".join(a.platforms) if a.platforms else "",
                    "|".join(a.languages) if a.languages else "",
                    a.currency, a.spend_lower, a.spend_upper, a.impressions_lower, a.impressions_upper,
                ])


def _export_media(media, path: Path, fmt: str) -> None:
    if fmt == "jsonl":
        with open(path, "w", encoding="utf-8") as f:
            for m in media:
                f.write(json.dumps({
                    "id": m.id, "ad_id": m.ad_id, "source_url": m.source_url,
                    "media_type": m.media_type, "storage_key": m.storage_key,
                    "mime_type": m.mime_type, "file_size": m.file_size,
                    "sha256": m.sha256, "phash": m.phash,
                    "width": m.width, "height": m.height,
                    "download_status": m.download_status,
                    "http_status": m.http_status, "error_message": m.error_message,
                    "attempt_count": m.attempt_count,
                    "created_at": m.created_at, "updated_at": m.updated_at,
                }, default=_json_serial) + "\n")
    else:
        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow([
                "id", "ad_id", "source_url", "media_type", "storage_key",
                "mime_type", "file_size", "sha256", "width", "height",
                "download_status", "http_status", "attempt_count",
            ])
            for m in media:
                writer.writerow([
                    m.id, m.ad_id, m.source_url, m.media_type, m.storage_key,
                    m.mime_type, m.file_size, m.sha256, m.width, m.height,
                    m.download_status, m.http_status, m.attempt_count,
                ])


def main() -> int:
    parser = argparse.ArgumentParser(description="Export Meta Ads dataset from PostgreSQL")
    parser.add_argument("--output", type=str, default="exports/", help="Output directory")
    parser.add_argument("--format", type=str, choices=["csv", "jsonl"], default="csv", help="Export format")
    parser.add_argument("--campaign-id", type=int, default=None, help="Filter by campaign ID")
    parser.add_argument("--data-source", type=str, default="live", choices=["live", "fixture", "all"], help="Data source filter (default: live)")
    args = parser.parse_args()
    asyncio.run(export(args))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
