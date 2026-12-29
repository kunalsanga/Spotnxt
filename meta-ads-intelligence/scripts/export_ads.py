#!/usr/bin/env python3
"""Ad-level export (TASK 4).

Exports every ad with its full brand-verification, D2C qualification,
identity, creative, and URL context. ``ad_library_url`` (the specific
Meta Ad Library page for the ad) and ``landing_url`` (the advertiser
website the ad sends users to) are kept strictly separate.

Usage:
    python scripts/export_ads.py --source live --output reports/live_ads.csv
    python scripts/export_ads.py --source all  --output reports/all_ads.csv
    python scripts/export_ads.py --source live --campaign-id 42 --output reports/campaign_42.jsonl
    python scripts/export_ads.py --source live --limit 1000
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select

from app.db.session import create_engine_and_sessionmaker, dispose_engine
from app.models import Ad, Brand, MediaAsset

# Column order (stable, matches the TASK 4 spec).
FIELDNAMES = EXPORT_COLUMNS = [
    # Brand context
    "requested_brand",
    "verified_brand_name",
    "brand_verification_status",
    "brand_match_confidence",
    "d2c_status",
    "d2c_confidence",
    # Page context
    "page_name",
    "page_id",
    "page_url",
    # Ad identity
    "meta_ad_id",
    "ad_library_url",
    # Creative
    "primary_text",
    "headline",
    "description",
    "cta",
    "landing_url",
    "image_url",
    "video_url",
    # Dates / delivery
    "start_date",
    "end_date",
    "platforms",
    "languages",
    # Source-limited commercial fields
    "spend_lower",
    "impressions_lower",
    "currency",
    # Provenance + local media reference (first downloaded asset)
    "data_source",
    "media_file",
    "media_sha256",
]


def _json_serial(obj):
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if isinstance(obj, Decimal):
        return float(obj)
    return str(obj)


def _csv_value(v):
    if v is None:
        return ""
    if isinstance(v, (datetime, date, Decimal)):
        return str(v)
    if isinstance(v, list):
        return "|".join(str(x) for x in v)
    return v


async def build_rows(
    session_factory,
    *,
    source: str = "all",
    campaign_id: int | None = None,
    limit: int | None = None,
) -> list[dict]:
    """Load ads with brand context and build export row dicts.

    ``ad_library_url`` (Meta Ad Library page for this ad) and
    ``landing_url`` (advertiser website) stay strictly separate columns.
    """
    async with session_factory() as session:
        # ── Media lookup: ad_id -> local references ──────────────
        # Prefer the downloaded image asset; fall back to any downloaded asset.
        media_by_ad: dict[int, tuple[str, str | None, bool]] = {}
        media_query = select(
            MediaAsset.ad_id,
            MediaAsset.storage_key,
            MediaAsset.sha256,
            MediaAsset.download_status,
            MediaAsset.media_type,
        )
        if campaign_id:
            media_query = media_query.join(Ad, MediaAsset.ad_id == Ad.id).where(
                Ad.campaign_id == campaign_id
            )
        for ad_id, storage_key, sha256, dl_status, media_type in (
            await session.execute(media_query)
        ).all():
            if ad_id is None or dl_status != "downloaded":
                continue
            is_image = media_type == "image"
            existing = media_by_ad.get(ad_id)
            if existing is None or (is_image and existing[2] is False):
                media_by_ad[ad_id] = (storage_key or "", sha256, is_image)

        # ── Ads joined with brand context ────────────────────────
        ad_query = (
            select(Ad, Brand)
            .join(Brand, Ad.brand_id == Brand.id)
            .order_by(Ad.id)
        )
        if campaign_id:
            ad_query = ad_query.where(Ad.campaign_id == campaign_id)
        if source != "all":
            ad_query = ad_query.where(Ad.data_source == source)

        rows: list[dict] = []
        for ad, brand in (await session.execute(ad_query)).all():
            rows.append(
                {
                    "requested_brand": brand.name,
                    "verified_brand_name": brand.page_name or brand.name,
                    "brand_verification_status": brand.brand_verification_status or "",
                    "brand_match_confidence": brand.brand_match_confidence,
                    "d2c_status": brand.d2c_status or "",
                    "d2c_confidence": brand.d2c_confidence,
                    "page_name": ad.page_name or brand.page_name or "",
                    "page_id": ad.page_id or brand.page_id or "",
                    "page_url": brand.page_url or "",
                    "meta_ad_id": ad.meta_ad_id,
                    "ad_library_url": ad.ad_library_url or "",
                    "primary_text": ad.primary_text,
                    "headline": ad.headline,
                    "description": ad.description,
                    "cta": ad.cta,
                    "landing_url": ad.landing_url or "",
                    "image_url": ad.image_url or "",
                    "video_url": ad.video_url or "",
                    "start_date": ad.started_date,
                    "end_date": ad.ended_date,
                    "platforms": ad.platforms,
                    "languages": ad.languages,
                    "spend_lower": ad.spend_lower,
                    "impressions_lower": ad.impressions_lower,
                    "currency": ad.currency,
                    "data_source": ad.data_source or "",
                    "media_file": (media_by_ad.get(ad.id) or ("", None, False))[0],
                    "media_sha256": (media_by_ad.get(ad.id) or ("", None, False))[1] or "",
                }
            )
            if limit and len(rows) >= limit:
                break
    return rows


def write_csv(rows: list[dict], path: str) -> None:
    """Write rows as CSV with the stable column order (BOM for Excel)."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDNAMES, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: _csv_value(v) for k, v in row.items()})


async def run_export(args: argparse.Namespace) -> int:
    engine, session_factory = create_engine_and_sessionmaker()
    try:
        rows = await build_rows(
            session_factory,
            source=args.source,
            campaign_id=args.campaign_id,
            limit=args.limit,
        )
        write_csv(rows, args.output)
        print(f"Exported {len(rows)} ads ({args.source}) -> {args.output}")
        return 0
    finally:
        await dispose_engine()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Ad-level export with brand verification + D2C context"
    )
    parser.add_argument(
        "--source", type=str, default="live",
        choices=["live", "fixture", "all"],
        help="Ad data_source filter (default: live)",
    )
    parser.add_argument("--output", type=str, default="reports/ads.csv", help="Output CSV path")
    parser.add_argument("--campaign-id", type=int, default=None, help="Filter by campaign")
    parser.add_argument("--limit", type=int, default=None, help="Export at most N ads")
    args = parser.parse_args()
    return asyncio.run(run_export(args))


if __name__ == "__main__":
    raise SystemExit(main())