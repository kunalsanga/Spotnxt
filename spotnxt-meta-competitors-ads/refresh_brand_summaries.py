#!/usr/bin/env python3
"""
Refresh Brand Intelligence Summaries (no scraping)
===================================================

Recomputes and idempotently upserts brand_intelligence rows for the tracked lending
brands from whatever ads already exist in competitor_ads_staging.

Use this when you want to:
- Backfill brand summaries after the table was created on an existing DB
- Re-derive summaries after manual ad fixes / scoring changes
- Avoid a full Playwright scrape but still get up-to-date brand rollups

Usage:
    python refresh_brand_summaries.py              # all tracked lending brands
    python refresh_brand_summaries.py Navi CASHe   # subset of brands
"""

import sys
import os

os.chdir(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.getcwd())

import psycopg
from config import settings
from brand_config import LENDING_BRANDS, LENDING_NICHE, LENDING_COUNTRY, get_canonical_brand_name

# Reuse the shared sync logic from the main collection script
from collect_lending_brands import (
    get_db_conn,
    db_refresh_brand_intelligence,
    db_init_columns,
)


def main():
    # Allow refreshing a subset: python refresh_brand_summaries.py Navi CASHe
    requested = [arg for arg in sys.argv[1:] if not arg.startswith("-")]
    
    conn = get_db_conn()
    try:
        db_init_columns(conn)  # ensures brand_intelligence table exists
        print("Database ready\n")
        
        if requested:
            brands = requested
        else:
            cur = conn.cursor()
            cur.execute("SELECT DISTINCT competitor_id FROM competitor_ads_staging WHERE competitor_id IS NOT NULL")
            staging_brands = [row[0] for row in cur.fetchall()]
            
            brand_set = set(LENDING_BRANDS)
            for b in staging_brands:
                brand_set.add(get_canonical_brand_name(b))
            brands = sorted(list(brand_set))

        print("=" * 70)
        print("BRAND INTELLIGENCE SUMMARY REFRESH (no scraping)")
        print("=" * 70)
        print(f"Brands: {len(brands)}")
        print()

        print(f"{'Brand':<15} {'Collected':>10} {'Active':>7} {'Inactive':>9} {'Est.Spend':>12} {'TopAds':>7} Status")
        print("-" * 90)

        total_active = 0
        total_collected = 0
        for brand in brands:
            try:
                s = db_refresh_brand_intelligence(
                    conn, brand, brand,
                    niche=LENDING_NICHE,
                    country_code=LENDING_COUNTRY,
                )
                total_active += s["active_ads"]
                total_collected += s["total_collected_ads"]
                print(
                    f"{s['brand']:<15} {s['total_collected_ads']:>10} {s['active_ads']:>7} "
                    f"{s['inactive_ads']:>9} {s['estimated_total_spend']:>12.2f} "
                    f"{s['top_ads_count']:>7} OK"
                )
            except Exception as e:
                print(f"{brand:<15} {'-':>10} {'-':>7} {'-':>9} {'-':>12} {'-':>7} ERROR: {e}")

        print("-" * 90)
        print(f"{'TOTAL':<15} {total_collected:>10} {total_active:>7}")

        print()
        print("Verifying brand_intelligence table contents:")
        print("-" * 70)
        cur = conn.cursor()
        cur.execute("""
            SELECT brand, total_collected_ads, active_ads, inactive_ads,
                   estimated_total_spend, actual_spend_available, top_ads_count, updated_at
            FROM brand_intelligence
            ORDER BY active_ads DESC, brand ASC
        """)
        rows = cur.fetchall()
        if not rows:
            print("  (no rows)")
        sum_active = 0
        for r in rows:
            est = f"{r[4]:.2f}" if r[4] is not None else "None"
            sum_active += r[2] or 0
            print(f"  {r[0]:<15} collected={r[1]:<4} active={r[2]:<4} inactive={r[3]:<4} est_spend={est:<12} actual={r[5]!s:<6} top_ads={r[6]}")
        print(f"\nTotal rows in brand_intelligence: {len(rows)} | TOTAL ACTIVE ADS: {sum_active}")
    finally:
        conn.close()

    print("\nDONE")


if __name__ == "__main__":
    main()
