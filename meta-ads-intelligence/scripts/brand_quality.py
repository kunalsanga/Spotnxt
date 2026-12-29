#!/usr/bin/env python3
"""Brand quality report (TASK 12).

Per-campaign report of brand resolution / verification / D2C quality so
questionable matches can be inspected manually.

Usage:
    python scripts/brand_quality.py --campaign-id 5
    python scripts/brand_quality.py --campaign-id 5 --csv reports/brand_quality_5.csv
    python scripts/brand_quality.py --campaign-id 5 --flagged   # only questionable rows
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import func, select

from app.core.config import get_settings
from app.db.session import create_engine_and_sessionmaker, dispose_engine
from app.models import Ad, Brand, ScrapeJob

# ASCII-safe markers (Windows consoles often cannot render unicode).
MARK_OK = "[OK]"
MARK_WARN = "[~~]"
MARK_BAD = "[X]"

REVIEW_THRESHOLD_QUESTIONABLE = 0.70  # below this confidence => flagged


def _verdict(brand: Brand) -> str:
    """One-word human verdict for a brand row."""
    v = (brand.brand_verification_status or "").upper()
    if v == "REJECTED":
        return MARK_BAD
    if brand.outcome in ("WRONG_PAGE", "NOT_FOUND", "D2C_REJECTED"):
        return MARK_BAD
    if v == "REVIEW":
        return MARK_WARN
    conf = brand.brand_match_confidence or 0.0
    if v == "CONFIRMED" and conf < REVIEW_THRESHOLD_QUESTIONABLE:
        return MARK_WARN
    if brand.outcome in ("RATE_LIMITED", "TEMPORARY_ERROR", "RESOLUTION_FAILED"):
        return MARK_WARN
    return MARK_OK


def _fmt_confidence(value: float | None) -> str:
    return f"{value:.2f}" if value is not None else "-"


async def build_rows(session_factory, campaign_id: int) -> list[dict]:
    """Load joined Brand/ScrapeJob rows for the campaign."""
    async with session_factory() as session:
        result = await session.execute(
            select(Brand, ScrapeJob)
            .join(ScrapeJob, ScrapeJob.brand_id == Brand.id)
            .where(ScrapeJob.campaign_id == campaign_id)
            .order_by(ScrapeJob.id)
        )
        rows: list[dict] = []
        for brand, job in result.all():
            ads_count = (
                await session.execute(
                    select(func.count()).select_from(Ad).where(Ad.brand_id == brand.id)
                )
            ).scalar_one()
            rows.append(
                {
                    "brand_id": brand.id,
                    "requested_brand": brand.name,
                    "resolved_brand": brand.page_name or "",
                    "meta_page": brand.page_name or "",
                    "page_id": brand.page_id or "",
                    "confidence": brand.brand_match_confidence,
                    "verification_status": brand.brand_verification_status or "",
                    "d2c_status": brand.d2c_status or "",
                    "d2c_confidence": brand.d2c_confidence,
                    "reason": (
                        brand.brand_verification_reason
                        or brand.resolution_reason
                        or ""
                    ),
                    "ads_found": int(ads_count or 0),
                    "failure_type": brand.outcome or "",
                    "job_status": job.status,
                    "verdict": _verdict(brand),
                }
            )
    return rows


def print_report(rows: list[dict], campaign_id: int, flagged_only: bool) -> None:
    shown = [r for r in rows if not flagged_only or r["verdict"] != MARK_OK]
    total = len(rows)
    flagged = sum(1 for r in rows if r["verdict"] == MARK_BAD)
    warned = sum(1 for r in rows if r["verdict"] == MARK_WARN)

    confirmed = sum(1 for r in rows if r["verification_status"] == "CONFIRMED")
    review = sum(1 for r in rows if r["verification_status"] == "REVIEW")
    rejected = sum(1 for r in rows if r["verification_status"] == "REJECTED")
    d2c = sum(1 for r in rows if r["d2c_status"] in ("D2C", "CONSUMER_BRAND"))
    zero_ads = sum(1 for r in rows if r["failure_type"] == "ZERO_ADS")
    rate_limited = sum(1 for r in rows if r["failure_type"] == "RATE_LIMITED")
    completed = sum(1 for r in rows if r["job_status"] == "COMPLETED")

    denom = max(1, total)
    print()
    print("=" * 78)
    print(f"BRAND QUALITY REPORT - campaign {campaign_id}")
    print("=" * 78)
    print()
    print("Summary:")
    print(f"  Brands:            {total}")
    print(f"  Completed:         {completed}")
    print(f"  Confirmed:         {confirmed} ({confirmed / denom:.1%})")
    print(f"  Review:            {review} ({review / denom:.1%})")
    print(f"  Rejected:          {rejected} ({rejected / denom:.1%})")
    print(f"  D2C/consumer:      {d2c} ({d2c / denom:.1%})")
    print(f"  Zero-ad brands:    {zero_ads} ({zero_ads / denom:.1%})")
    print(f"  Rate-limited:      {rate_limited} ({rate_limited / denom:.1%})")
    print(f"  Wrong-match rate:  {flagged / denom:.1%} (rejected + wrong-page/not-found)")
    print(f"  Flagged (bad):     {flagged}")
    print(f"  Flagged (warn):    {warned}")
    print()

    if not shown:
        print("No rows to display." + (" (all OK)" if flagged_only else ""))
        return

    header = (
        f"{'#':>4} {'Requested':<24} {'Resolved':<24} {'Page ID':<18} "
        f"{'Conf':>5} {'Verify':<9} {'D2C':<14} {'Ads':>5} {'Failure':<16} {'V'}"
    )
    print("-" * len(header))
    print(header)
    print("-" * len(header))
    for i, r in enumerate(shown, 1):
        print(
            f"{i:>4} {r['requested_brand'][:24]:<24} {r['resolved_brand'][:24]:<24} "
            f"{r['page_id'][:18]:<18} {_fmt_confidence(r['confidence']):>5} "
            f"{r['verification_status'][:9]:<9} {r['d2c_status'][:14]:<14} "
            f"{r['ads_found']:>5} {r['failure_type'][:16]:<16} {r['verdict']}"
        )
    print("-" * len(header))
    print()


def write_csv(rows: list[dict], path: str) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "brand_id", "requested_brand", "resolved_brand", "meta_page", "page_id",
        "confidence", "verification_status", "d2c_status", "d2c_confidence",
        "reason", "ads_found", "failure_type", "job_status", "verdict",
    ]
    with open(target, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for r in rows:
            writer.writerow(r)
    print(f"CSV written to {target}")


async def run(args: argparse.Namespace) -> int:
    settings = get_settings()
    _engine, session_factory = create_engine_and_sessionmaker(settings)
    try:
        rows = await build_rows(session_factory, args.campaign_id)
        if not rows:
            print(f"No brands found for campaign {args.campaign_id}.", file=sys.stderr)
            return 1
        print_report(rows, args.campaign_id, args.flagged)
        if args.csv:
            write_csv(rows, args.csv)
        if args.json:
            target = Path(args.json)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(rows, indent=2, default=str), encoding="utf-8")
            print(f"JSON written to {target}")
        return 0
    finally:
        await dispose_engine()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Brand quality report for a campaign")
    parser.add_argument("--campaign-id", type=int, required=True)
    parser.add_argument("--csv", type=str, default=None, help="Write per-brand CSV")
    parser.add_argument("--json", type=str, default=None, help="Write per-brand JSON")
    parser.add_argument(
        "--flagged", action="store_true",
        help="Show only flagged/warning rows (questionable matches)",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main())
