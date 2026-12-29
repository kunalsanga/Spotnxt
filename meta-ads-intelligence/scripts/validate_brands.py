#!/usr/bin/env python3
"""Brand validation pipeline - dry-run (TASK 3).

Resolves and verifies a brand list against Meta's typeahead, then runs
D2C qualification - WITHOUT collecting a single ad or touching the
database.

Pipeline (per brand):

    INPUT BRAND
        ↓
    RESOLVE META PAGE   (typeahead -> candidates)
        ↓
    VERIFY PAGE         (multi-signal: CONFIRMED / REVIEW / REJECTED)
        ↓
    QUALIFY D2C         (D2C / CONSUMER_BRAND / RETAILER / ... )
        ↓
    (stop - no ad collection in dry-run mode)

Usage:
    python scripts/validate_brands.py --brands-file scripts/brands_live_1000.txt
    python scripts/validate_brands.py --brands-file brands.txt --country US --limit 50
    python scripts/validate_brands.py --brands-file brands.txt --output reports/brand_validation.csv
    python scripts/validate_brands.py --brands-file brands.txt --fixture   # offline smoke test

Output columns (terminal + CSV):
    requested_brand, resolved_page, page_id, page_url, confidence,
    verification_status, d2c_status, d2c_confidence, reason
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import logging
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.brand_qualification import qualify_brand
from app.sources import create_source
from app.sources.base import SourceError
from app.services.brand_resolution import VerificationStatus

logger = logging.getLogger("validate_brands")


def read_brands_file(path: str, limit: int | None = None) -> list[str]:
    """Read brand names from a text file (one per line, 'Name,page_id' supported)."""
    brands: list[str] = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            name = line.split(",")[0].strip()
            if name:
                brands.append(name)
            if limit and len(brands) >= limit:
                break
    return brands


async def validate_one(source, requested: str, country: str) -> dict:
    """Resolve + verify + qualify one brand. Never collects ads."""
    started = time.perf_counter()
    row: dict = {
        "requested_brand": requested,
        "resolved_page": "",
        "page_id": "",
        "page_url": "",
        "confidence": None,
        "verification_status": "",
        "d2c_status": "",
        "d2c_confidence": None,
        "reason": "",
        "candidate_count": 0,
        "duration_ms": 0,
    }
    try:
        ref = await source.resolve_brand(requested, country)
        row.update(
            resolved_page=ref.page_name,
            page_id=ref.page_id,
            page_url=ref.page_url or "",
            confidence=round(ref.brand_match_confidence or 0.0, 4),
            verification_status=ref.brand_verification_status or "RESOLVED",
            reason=ref.brand_verification_reason or ref.resolution_reason or "",
            candidate_count=len(ref.alternatives or []),
        )
        qual = qualify_brand(
            requested,
            _page_from_ref(ref),
            min_confidence=_min_conf(),
        )
        row["d2c_status"] = qual.status.value
        row["d2c_confidence"] = qual.confidence
        row["reason"] = f"{row['reason']} || D2C: {qual.reason}"
    except SourceError as exc:
        row["verification_status"] = "REJECTED"
        row["reason"] = str(exc)[:600]
    except Exception as exc:  # noqa: BLE001 - report any resolution failure
        row["verification_status"] = "ERROR"
        row["reason"] = f"{type(exc).__name__}: {exc}"[:600]
    row["duration_ms"] = int((time.perf_counter() - started) * 1000)
    return row


def _page_from_ref(ref):
    """Wrap the selected-page signals from a BrandReference into a PageHit
    for D2C qualification."""
    from app.sources.base import PageHit

    return PageHit(
        page_id=ref.page_id,
        page_name=ref.page_name,
        page_url=ref.page_url,
        category=ref.page_category,
        page_description=ref.page_description,
    )


def _min_conf() -> float:
    from app.core.config import get_settings

    return get_settings().d2c_min_confidence


async def run_validation(args: argparse.Namespace) -> list[dict]:
    from app.core.config import get_settings

    settings = get_settings()
    if args.concurrency:
        settings.max_concurrency = args.concurrency

    if args.fixture:
        source = create_source(
            "fixture",
            ads_per_page=args.ads_per_page or 8,
            pages_per_brand=args.pages_per_brand or 3,
        )
    else:
        source = create_source(settings.meta_source)

    brands = read_brands_file(args.brands_file, args.limit)
    if not brands:
        print("No brands found in file.", file=sys.stderr)
        return []

    print("=" * 72)
    print("BRAND VALIDATION (dry-run - no ads collected, no DB writes)")
    print("=" * 72)
    print(f"Brands: {len(brands)} | Country: {args.country} | Source: {source.name}")
    print()

    sem = asyncio.Semaphore(args.concurrency)
    started = time.time()

    async def one(requested: str) -> dict:
        async with sem:
            return await validate_one(source, requested, args.country)

    rows = await asyncio.gather(*(one(b) for b in brands))
    runtime = time.time() - started

    # ── Terminal report ──────────────────────────────────────────────
    for row in rows:
        status = row["verification_status"]
        # ASCII markers (Windows cp1252 consoles cannot print unicode glyphs)
        icon = "OK" if status in ("CONFIRMED", "RESOLVED") else ("??" if status == "REVIEW" else "!!")
        print(f"[{icon}] {row['requested_brand']}")
        print(f"      page      : {row['resolved_page'] or '-'} (id={row['page_id'] or '-'})")
        print(f"      confidence: {row['confidence'] if row['confidence'] is not None else '-'}  status={status}")
        print(f"      d2c       : {row['d2c_status'] or '-'} (conf={row['d2c_confidence'] if row['d2c_confidence'] is not None else '-'})")
        print(f"      reason    : {row['reason'][:220]}")
        print()

    _print_summary(rows, runtime)

    if args.output:
        _write_csv(rows, args.output)
    if args.json:
        _write_json(rows, args.json, runtime)
    return rows


def _print_summary(rows: list[dict], runtime: float) -> None:
    statuses = Counter(r["verification_status"] or "?" for r in rows)
    d2c = Counter(r["d2c_status"] or "UNKNOWN" for r in rows)
    total = len(rows) or 1
    print("=" * 72)
    print("SUMMARY")
    print("=" * 72)
    print(f"Validated: {len(rows)} brands in {runtime:.1f}s ({len(rows)/(runtime/60) if runtime else 0:.1f} brands/min)")
    print()
    print("Verification:")
    for status in ("CONFIRMED", "REVIEW", "REJECTED", "ERROR"):
        if statuses.get(status):
            print(f"  {status:10s}: {statuses[status]:4d}  ({statuses[status]/total*100:.1f}%)")
    print()
    print("D2C classification:")
    for status, count in d2c.most_common():
        print(f"  {status:16s}: {count:4d}  ({count/total*100:.1f}%)")
    print()
    confirmed = statuses.get("CONFIRMED", 0)
    review = statuses.get("REVIEW", 0)
    rejected = statuses.get("REJECTED", 0) + statuses.get("ERROR", 0)
    if confirmed:
        print(f"  → {confirmed} brands would proceed directly into collection")
    if review:
        print(f"  → {review} brands are REVIEW - would need manual check before relying")
    if rejected:
        print(f"  → {rejected} brands would be rejected before ad collection")
    print("=" * 72)


def _write_csv(rows: list[dict], path: str) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "requested_brand", "resolved_page", "page_id", "page_url",
        "confidence", "verification_status", "d2c_status", "d2c_confidence",
        "reason", "candidate_count", "duration_ms",
    ]
    with open(target, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
    print(f"CSV validation report written to {target}")


def _write_json(rows: list[dict], path: str, runtime: float) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "runtime_s": round(runtime, 2),
        "brands": rows,
    }
    target.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    print(f"JSON validation report written to {target}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Meta Ads Intelligence - dry-run brand validation (resolve + verify + qualify D2C)"
    )
    parser.add_argument("--brands-file", type=str, required=True, help="Path to brands file (one per line)")
    parser.add_argument("--country", type=str, default="US", help="Country code")
    parser.add_argument("--limit", type=int, default=None, help="Only validate the first N brands")
    parser.add_argument("--concurrency", type=int, default=2, help="Max concurrent resolution requests")
    parser.add_argument("--fixture", action="store_true", help="Use fixture data (offline smoke test)")
    parser.add_argument("--ads-per-page", type=int, default=8, help="Fixture ads per page")
    parser.add_argument("--pages-per-brand", type=int, default=3, help="Fixture pages per brand")
    parser.add_argument("--output", type=str, default=None, help="CSV report path")
    parser.add_argument("--json", type=str, default=None, help="JSON report path")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s - %(message)s",
        stream=sys.stdout,
    )
    rows = asyncio.run(run_validation(args))
    return 0 if rows else 1


if __name__ == "__main__":
    raise SystemExit(main())