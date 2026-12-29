#!/usr/bin/env python3
"""Ad URL validation report (TASK 5).

For every stored ad, checks:

- ``meta_ad_id`` exists
- ``ad_library_url`` exists for live ads
- ``ad_library_url`` is well-formed (http(s) + host)
- ``ad_library_url`` corresponds to the stored Meta ad identity when the
  URL embeds an ``id`` query parameter (must equal ``meta_ad_id``)
- ``landing_url`` remains a separate field and is well-formed when present

Nothing is deleted or modified - this is a report only.

Usage:
    python scripts/validate_urls.py --source live
    python scripts/validate_urls.py --source live --campaign-id 42
    python scripts/validate_urls.py --source all  --output reports/url_issues.csv
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import func, select

from app.db.session import create_engine_and_sessionmaker, dispose_engine
from app.models import Ad


def _url_status(url: str | None) -> tuple[bool, str]:
    """Return (is_valid, reason) for a URL."""
    if not url:
        return False, "missing"
    try:
        parsed = urlparse(url)
    except ValueError:
        return False, "unparseable"
    if parsed.scheme not in ("http", "https"):
        return False, f"bad scheme '{parsed.scheme or 'none'}'"
    if not parsed.netloc:
        return False, "no host"
    return True, ""


def _ad_library_id(url: str | None) -> str | None:
    """Extract the Meta ad id from an ad library URL if embedded."""
    if not url:
        return None
    try:
        parsed = urlparse(url)
        ids = parse_qs(parsed.query).get("id")
    except ValueError:
        return None
    return ids[0] if ids else None


async def run_validation(args: argparse.Namespace) -> int:
    engine, session_factory = create_engine_and_sessionmaker()
    try:
        async with session_factory() as session:
            query = select(Ad)
            if args.campaign_id:
                query = query.where(Ad.campaign_id == args.campaign_id)
            if args.source != "all":
                query = query.where(Ad.data_source == args.source)

            ads = (await session.execute(query.order_by(Ad.id))).scalars().all()

            total = len(ads)
            stats = {
                "valid_ad_library": 0,
                "missing_ad_library": 0,
                "malformed_ad_library": 0,
                "mismatched_ad_library": 0,
                "missing_landing": 0,
                "malformed_landing": 0,
                "missing_meta_ad_id": 0,
            }
            issues: list[dict] = []

            for ad in ads:
                flags: list[str] = []
                if not ad.meta_ad_id:
                    stats["missing_meta_ad_id"] += 1
                    flags.append("missing_meta_ad_id")

                lib_valid, lib_reason = _url_status(ad.ad_library_url)
                if ad.data_source == "live" and not ad.ad_library_url:
                    stats["missing_ad_library"] += 1
                    flags.append("missing_ad_library_url")
                elif not lib_valid:
                    stats["malformed_ad_library"] += 1
                    flags.append(f"malformed_ad_library_url:{lib_reason}")
                elif ad.meta_ad_id:
                    embedded = _ad_library_id(ad.ad_library_url)
                    if embedded is not None and embedded != ad.meta_ad_id:
                        stats["mismatched_ad_library"] += 1
                        flags.append(f"ad_library_url id={embedded} != meta_ad_id={ad.meta_ad_id}")
                    else:
                        stats["valid_ad_library"] += 1

                landing_valid, landing_reason = _url_status(ad.landing_url)
                if not ad.landing_url:
                    stats["missing_landing"] += 1
                    flags.append("missing_landing_url")
                elif not landing_valid:
                    stats["malformed_landing"] += 1
                    flags.append(f"malformed_landing_url:{landing_reason}")

                if flags:
                    issues.append(
                        {
                            "ad_id": ad.id,
                            "meta_ad_id": ad.meta_ad_id,
                            "page_id": ad.page_id or "",
                            "page_name": ad.page_name or "",
                            "ad_library_url": ad.ad_library_url or "",
                            "landing_url": ad.landing_url or "",
                            "data_source": ad.data_source or "",
                            "flags": "|".join(flags),
                        }
                    )

            # ── Report ──────────────────────────────────────────────
            print("=" * 72)
            print("AD URL VALIDATION REPORT")
            print("=" * 72)
            print(f"Source : {args.source}" + (f" | campaign_id={args.campaign_id}" if args.campaign_id else ""))
            print(f"Total ads: {total:,}")
            print()
            print(f"  Valid Ad Library URLs : {stats['valid_ad_library']:>10,}")
            print(f"  Missing Ad Library URLs: {stats['missing_ad_library']:>10,}")
            print(f"  Malformed Ad Library   : {stats['malformed_ad_library']:>10,}")
            print(f"  Mismatched ad id       : {stats['mismatched_ad_library']:>10,}")
            print(f"  Missing landing URLs   : {stats['missing_landing']:>10,}")
            print(f"  Malformed landing URLs : {stats['malformed_landing']:>10,}")
            print(f"  Missing meta_ad_id     : {stats['missing_meta_ad_id']:>10,}")
            print(f"  Records flagged        : {len(issues):>10,}")
            print("=" * 72)
            print("NOTE: no records were modified or deleted - report only.")

            if args.output and issues:
                out = Path(args.output)
                out.parent.mkdir(parents=True, exist_ok=True)
                with open(out, "w", newline="", encoding="utf-8") as fh:
                    writer = csv.DictWriter(
                        fh,
                        fieldnames=[
                            "ad_id", "meta_ad_id", "page_id", "page_name",
                            "ad_library_url", "landing_url", "data_source", "flags",
                        ],
                    )
                    writer.writeheader()
                    writer.writerows(issues)
                print(f"Issues written to {out}")
            return 0
    finally:
        await dispose_engine()


def main() -> int:
    parser = argparse.ArgumentParser(description="Ad URL validation report")
    parser.add_argument(
        "--source", type=str, default="live",
        choices=["live", "fixture", "all"],
        help="Ad data_source filter (default: live)",
    )
    parser.add_argument("--campaign-id", type=int, default=None, help="Filter by campaign")
    parser.add_argument("--output", type=str, default=None, help="CSV of flagged records")
    args = parser.parse_args()
    return asyncio.run(run_validation(args))


if __name__ == "__main__":
    raise SystemExit(main())