#!/usr/bin/env python3
"""
Lending Brands Intelligence Collection
=======================================
Collects active ads for the lending brands from Meta Ad Library,
stores in PostgreSQL with full intelligence fields,
and computes creative reuse, signal scores, and brand-level aggregation.

Uses sync APIs to avoid Windows event loop conflicts between psycopg and playwright.
"""

import sys
import os
import time
import json
import hashlib
import re
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Optional
from collections import defaultdict

# Ensure we're in the project root
os.chdir(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.getcwd())

# ─────────────────────────────────────────────
# Sync DB helpers (using psycopg directly)
# ─────────────────────────────────────────────

import psycopg
from config import settings


def get_db_conn():
    """Get a synchronous psycopg connection."""
    url = settings.COMPETITOR_DB_URL
    return psycopg.connect(url, sslmode="require")


def db_init_columns(conn):
    """Add any missing intelligence columns to competitor_ads_staging."""
    cursor = conn.cursor()

    # Check if id column has a default (UUID)
    cursor.execute("""
        SELECT column_default FROM information_schema.columns
        WHERE table_name = 'competitor_ads_staging' AND column_name = 'id'
    """)
    id_default = cursor.fetchone()
    if id_default and not id_default[0]:
        cursor.execute('ALTER TABLE competitor_ads_staging ALTER COLUMN id SET DEFAULT gen_random_uuid()')
        conn.commit()
        print('  Set id default to gen_random_uuid()')

    # Ensure niche has a default
    try:
        cursor.execute("ALTER TABLE competitor_ads_staging ALTER COLUMN niche SET DEFAULT 'Unknown'")
        conn.commit()
        print('  Set niche default to Unknown')
    except Exception:
        conn.rollback()

    # Get existing columns
    cursor.execute("""
        SELECT column_name FROM information_schema.columns
        WHERE table_name = 'competitor_ads_staging'
    """)
    existing = {row[0] for row in cursor.fetchall()}

    new_columns = {
        'page_id': 'TEXT',
        'page_name': 'TEXT',
        'ad_library_url': 'TEXT',
        'headline': 'TEXT',
        'description': 'TEXT',
        'landing_url': 'TEXT',
        'image_url': 'TEXT',
        'video_url': 'TEXT',
        'thumbnail_url': 'TEXT',
        'media_type': 'TEXT',
        'media_hash': 'TEXT',
        "media_status": "TEXT DEFAULT 'pending'",
        'start_date': 'TIMESTAMPTZ',
        'end_date': 'TIMESTAMPTZ',
        'days_running': 'INTEGER',
        'platforms': 'JSONB',
        'platform_count': 'INTEGER DEFAULT 0',
        'countries': 'JSONB',
        'age_min': 'INTEGER',
        'age_max': 'INTEGER',
        'gender': 'TEXT',
        'creative_id': 'TEXT',
        'creative_reuse_count': 'INTEGER DEFAULT 1',
        'advertiser_active_ad_count': 'INTEGER DEFAULT 0',
        'actual_spend': 'TEXT',
        'actual_reach': 'TEXT',
        'actual_impressions': 'TEXT',
        'estimated_spend': 'DOUBLE PRECISION',
        'estimated_spend_min': 'DOUBLE PRECISION',
        'estimated_spend_max': 'DOUBLE PRECISION',
        'estimated_reach': 'DOUBLE PRECISION',
        'estimation_method': 'TEXT',
        'estimation_inputs': 'JSONB',
        'high_signal_score': 'INTEGER DEFAULT 0',
        'high_signal_creative': 'BOOLEAN DEFAULT FALSE',
        'signal_reasons': 'JSONB',
    }

    for col, dtype in new_columns.items():
        if col not in existing:
            try:
                cursor.execute(f'ALTER TABLE competitor_ads_staging ADD COLUMN {col} {dtype}')
                print(f'  Added column: {col}')
            except Exception as e:
                if 'already exists' not in str(e):
                    print(f'  Warning adding {col}: {e}')
                conn.rollback()

    # Brand-level intelligence summary table (idempotent)
    try:
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS brand_intelligence (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                brand TEXT UNIQUE NOT NULL,
                niche TEXT DEFAULT 'General',
                country_code TEXT DEFAULT 'ALL',
                total_collected_ads INTEGER DEFAULT 0,
                active_ads INTEGER DEFAULT 0,
                inactive_ads INTEGER DEFAULT 0,
                unique_creatives INTEGER DEFAULT 0,
                estimated_total_spend DOUBLE PRECISION,
                estimated_spend_ads_counted INTEGER DEFAULT 0,
                actual_spend_ads_count INTEGER DEFAULT 0,
                actual_spend_available BOOLEAN DEFAULT FALSE,
                avg_days_running DOUBLE PRECISION,
                max_days_running INTEGER,
                avg_high_signal_score DOUBLE PRECISION,
                max_high_signal_score INTEGER,
                high_signal_ads_count INTEGER DEFAULT 0,
                top_ads_count INTEGER DEFAULT 0,
                top_ads JSONB,
                platforms JSONB,
                last_collection_at TIMESTAMPTZ,
                created_at TIMESTAMPTZ DEFAULT NOW(),
                updated_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_brand_intelligence_brand ON brand_intelligence(brand)')

        # Idempotent migration for pre-existing tables: total_ads -> total_collected_ads
        cursor.execute("""
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_name = 'brand_intelligence' AND column_name = 'total_ads'
                ) AND NOT EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_name = 'brand_intelligence' AND column_name = 'total_collected_ads'
                ) THEN
                    ALTER TABLE brand_intelligence RENAME COLUMN total_ads TO total_collected_ads;
                END IF;
            END $$;
        """)
        cursor.execute("ALTER TABLE brand_intelligence ADD COLUMN IF NOT EXISTS inactive_ads INTEGER DEFAULT 0")
        conn.commit()
    except Exception as e:
        conn.rollback()
        print(f'  Warning creating brand_intelligence table: {e}')

    conn.commit()


def db_upsert_ad(conn, ad_data: Dict[str, Any], brand_name: str, competitor_id: str):
    """Insert or update a single ad record."""
    cursor = conn.cursor()

    ad_id = str(ad_data.get('library_id') or ad_data.get('ad_id', ''))
    if not ad_id or not ad_id.isdigit():
        slug = re.sub(r'[\W_]+', '', brand_name.lower())
        c_hash = hashlib.md5(f"{brand_name}_{ad_data.get('copy', '')}_{ad_data.get('ad_creative_url', '')}".encode()).hexdigest()[:10]
        ad_id = f"{slug}_{c_hash}"

    cursor.execute("SELECT id FROM competitor_ads_staging WHERE ad_id = %s", (ad_id,))
    existing = cursor.fetchone()

    start_date_raw = ad_data.get('start_date', 'N/A')
    start_date = None
    days_running = ad_data.get('days_running') or ad_data.get('run_days') or 1
    if start_date_raw and start_date_raw != 'N/A':
        for fmt in ['%d %b %Y', '%d %B %Y', '%Y-%m-%d']:
            try:
                start_date = datetime.strptime(start_date_raw.strip(), fmt)
                break
            except ValueError:
                continue

    if start_date and start_date.tzinfo is None:
        start_date = start_date.replace(tzinfo=timezone.utc)
    if not start_date:
        start_date = datetime.now(timezone.utc) - timedelta(days=days_running)

    media_url = ad_data.get('ad_creative_url') or ad_data.get('thumbnail_url', '')
    if media_url and media_url.startswith('http'):
        normalized = re.sub(r'\?.*', '', media_url)
        creative_id = hashlib.sha256(normalized.encode()).hexdigest()[:16]
    else:
        creative_id = hashlib.sha256((ad_data.get('copy', '') or 'unknown').encode()).hexdigest()[:16]

    platforms = ad_data.get('platforms', [])
    if isinstance(platforms, str):
        platforms = [p.strip() for p in platforms.split(',') if p.strip()]

    is_video = ad_data.get('media_type') == 'video'
    video_url = media_url if is_video else None
    image_url = media_url if not is_video else None

    landing_url = ad_data.get('landing_page', '')
    if landing_url == 'N/A':
        landing_url = None
    cta = ad_data.get('cta_text', 'Learn More')
    if cta == 'N/A':
        cta = 'Learn More'

    min_daily, max_daily = 500, 5000
    est_min = min_daily * max(1, days_running)
    est_max = max_daily * max(1, days_running)
    est_mid = (est_min + est_max) / 2

    ad_library_url = None
    if ad_id and ad_id.isdigit():
        ad_library_url = f"https://www.facebook.com/ads/library/?id={ad_id}"

    page_name = ad_data.get('page_name', brand_name)
    if page_name == 'Unknown':
        page_name = brand_name

    primary_text = ad_data.get('copy', '') or ad_data.get('ad_copy', '') or ''
    if primary_text == 'N/A':
        primary_text = ''

    if existing:
        cursor.execute("""
            UPDATE competitor_ads_staging SET
                competitor_id=%s, ad_copy_text=%s, cta_type=%s, format=%s,
                is_active=%s, days_active=%s, first_seen=%s, last_seen=NOW(),
                platforms=%s, creative_reuse_count=1,
                headline=%s, description=%s, landing_url=%s,
                image_url=%s, video_url=%s, thumbnail_url=%s, media_type=%s,
                start_date=%s, days_running=%s, creative_id=%s,
                page_name=%s, ad_library_url=%s,
                estimated_spend_min=%s, estimated_spend_max=%s, estimated_spend=%s,
                estimation_method=%s, permanent_url=%s, updated_at=NOW()
            WHERE ad_id=%s
        """, (
            competitor_id, primary_text, cta, ad_data.get('media_type', 'image'),
            True, days_running, start_date,
            json.dumps(platforms) if platforms else None,
            f"{page_name} Active Ad", f"Active for {days_running} days",
            landing_url, image_url, video_url, ad_data.get('thumbnail_url', ''),
            ad_data.get('media_type', 'image'), start_date, days_running,
            creative_id, page_name, ad_library_url,
            est_min, est_max, est_mid, 'daily_budget_range * days_running',
            media_url, ad_id
        ))
    else:
        cursor.execute("""
            INSERT INTO competitor_ads_staging (
                ad_id, competitor_id, ad_copy_text, cta_type, format,
                is_active, days_active, first_seen, last_seen,
                platforms, creative_reuse_count,
                headline, description, landing_url,
                image_url, video_url, thumbnail_url, media_type,
                start_date, days_running, creative_id,
                page_name, ad_library_url,
                estimated_spend_min, estimated_spend_max, estimated_spend,
                estimation_method, permanent_url,
                created_at, updated_at
            ) VALUES (
                %s,%s,%s,%s,%s, %s,%s,%s,NOW(), %s,1,
                %s,%s,%s, %s,%s,%s,%s, %s,%s,%s, %s,%s,
                %s,%s,%s, %s,%s, NOW(),NOW()
            )
        """, (
            ad_id, competitor_id, primary_text, cta, ad_data.get('media_type', 'image'),
            True, days_running, start_date,
            json.dumps(platforms) if platforms else None,
            f"{page_name} Active Ad", f"Active for {days_running} days",
            landing_url, image_url, video_url, ad_data.get('thumbnail_url', ''),
            ad_data.get('media_type', 'image'), start_date, days_running,
            creative_id, page_name, ad_library_url,
            est_min, est_max, est_mid, 'daily_budget_range * days_running',
            media_url
        ))
    conn.commit()
    return ad_id


def db_compute_creative_reuse(conn, competitor_id: str):
    """Compute creative reuse counts for a competitor."""
    cursor = conn.cursor()

    cursor.execute("""
        SELECT ad_id, creative_id FROM competitor_ads_staging
        WHERE competitor_id = %s AND is_active = true AND creative_id IS NOT NULL
    """, (competitor_id,))
    rows = cursor.fetchall()

    if not rows:
        return

    creative_groups = defaultdict(list)
    for ad_id, cid in rows:
        creative_groups[cid].append(ad_id)

    for cid, ad_ids in creative_groups.items():
        count = len(ad_ids)
        for ad_id in ad_ids:
            cursor.execute("""
                UPDATE competitor_ads_staging SET creative_reuse_count = %s WHERE ad_id = %s
            """, (count, ad_id))

    # Upsert into creative_reuse table
    try:
        cursor.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'creative_reuse'")
        cr_cols = {r[0] for r in cursor.fetchall()}

        if cr_cols:
            for cid, ad_ids in creative_groups.items():
                if len(ad_ids) < 2:
                    continue
                count = len(ad_ids)

                cursor.execute("""
                    SELECT video_url, image_url, thumbnail_url, media_type
                    FROM competitor_ads_staging WHERE ad_id = %s
                """, (ad_ids[0],))
                media_row = cursor.fetchone()
                media_url = (media_row[0] if media_row else None) or (media_row[1] if media_row else None)

                cursor.execute("SELECT id FROM creative_reuse WHERE creative_id = %s", (cid,))
                exists = cursor.fetchone()

                if exists:
                    cursor.execute("""
                        UPDATE creative_reuse SET reuse_count=%s, ad_ids=%s, last_seen=NOW(), is_high_signal=%s
                        WHERE creative_id=%s
                    """, (count, json.dumps(ad_ids), count >= 5, cid))
                else:
                    cursor.execute("""
                        INSERT INTO creative_reuse (creative_id, competitor_id, media_url, media_type, reuse_count, ad_ids, is_high_signal, first_seen, last_seen, created_at, updated_at)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, NOW(), NOW(), NOW(), NOW())
                    """, (cid, competitor_id, media_url, media_row[3] if media_row else 'image', count, json.dumps(ad_ids), count >= 5))
    except Exception as e:
        conn.rollback()
        print(f"    Warning: creative_reuse table update failed: {e}")
        return

    conn.commit()


def db_compute_signal_scores(conn, competitor_id: str):
    """Compute signal scores and high-signal creative flags for all ads."""
    cursor = conn.cursor()

    cursor.execute("""
        SELECT COUNT(*) FROM competitor_ads_staging WHERE competitor_id = %s AND is_active = true
    """, (competitor_id,))
    adv_count = cursor.fetchone()[0]

    cursor.execute("""
        SELECT ad_id, days_running, creative_reuse_count, platform_count
        FROM competitor_ads_staging WHERE competitor_id = %s AND is_active = true
    """, (competitor_id,))
    ads = cursor.fetchall()

    for ad_id, days, reuse, plat_count in ads:
        days = days or 1
        reuse = reuse or 1
        plat_count = plat_count or 0

        score = 0
        reasons = []

        # Duration signal (0-30)
        if days >= 90:
            score += 30
            reasons.append(f"running {days} days (very long)")
        elif days >= 30:
            score += 21
            reasons.append(f"running {days} days (long)")
        elif days >= 14:
            score += 12
            reasons.append(f"running {days} days")
        elif days >= 7:
            score += 6
            reasons.append(f"running {days} days")

        # Creative reuse signal (0-25)
        if reuse >= 10:
            score += 25
            reasons.append(f"creative reused {reuse} times (very high)")
        elif reuse >= 5:
            score += 17
            reasons.append(f"creative reused {reuse} times")
        elif reuse >= 2:
            score += 8
            reasons.append(f"creative reused {reuse} times")

        # Advertiser scale (0-20)
        if adv_count >= 50:
            score += 20
            reasons.append(f"advertiser has {adv_count} active ads (very large)")
        elif adv_count >= 20:
            score += 14
            reasons.append(f"advertiser has {adv_count} active ads")
        elif adv_count >= 5:
            score += 8
            reasons.append(f"advertiser has {adv_count} active ads")

        # Platform (0-10)
        if plat_count >= 3:
            score += 10
            reasons.append(f"present on {plat_count} platforms")
        elif plat_count >= 2:
            score += 6
            reasons.append(f"present on {plat_count} platforms")

        score = min(100, max(0, score))

        is_high = False
        if days >= 30 and reuse >= 3:
            is_high = True
            reasons.append(f"long-running ({days}d) with high reuse ({reuse}x)")
        if days >= 30 and adv_count >= 20:
            is_high = True
            reasons.append(f"long-running ({days}d) with large advertiser scale")
        if reuse >= 10:
            is_high = True
            reasons.append(f"very high creative reuse ({reuse}x)")

        cursor.execute("""
            UPDATE competitor_ads_staging SET
                high_signal_score = %s,
                signal_reasons = %s,
                high_signal_creative = %s,
                advertiser_active_ad_count = %s
            WHERE ad_id = %s
        """, (score, json.dumps(reasons), is_high, adv_count, ad_id))

    conn.commit()


def db_get_brand_summary(conn, competitor_id: str) -> Dict[str, Any]:
    """Get summary stats for a brand."""
    cursor = conn.cursor()

    cursor.execute("""
        SELECT
            COUNT(*) as total,
            COUNT(DISTINCT creative_id) as unique_creatives,
            MAX(creative_reuse_count) as max_reuse,
            AVG(days_running) as avg_days,
            MAX(days_running) as max_days,
            COUNT(CASE WHEN high_signal_creative THEN 1 END) as high_signal_count,
            AVG(high_signal_score) as avg_score,
            MAX(high_signal_score) as max_score
        FROM competitor_ads_staging
        WHERE competitor_id = %s AND is_active = true
    """, (competitor_id,))
    row = cursor.fetchone()

    cursor.execute("""
        SELECT creative_id, creative_reuse_count, days_running, high_signal_score
        FROM competitor_ads_staging
        WHERE competitor_id = %s AND is_active = true AND creative_id IS NOT NULL
        ORDER BY creative_reuse_count DESC NULLS LAST
        LIMIT 1
    """, (competitor_id,))
    top_creative = cursor.fetchone()

    cursor.execute("""
        SELECT DISTINCT jsonb_array_elements_text(platforms) as platform
        FROM competitor_ads_staging
        WHERE competitor_id = %s AND is_active = true AND platforms IS NOT NULL
    """, (competitor_id,))
    platforms = [r[0] for r in cursor.fetchall()]

    return {
        'total_ads': row[0] if row else 0,
        'unique_creatives': row[1] if row else 0,
        'max_reuse': row[2] if row else 0,
        'avg_days': round(float(row[3] or 0), 1) if row else 0,
        'max_days': row[4] if row else 0,
        'high_signal_count': row[5] if row else 0,
        'avg_score': round(float(row[6] or 0), 1) if row else 0,
        'max_score': row[7] if row else 0,
        'platforms': platforms,
        'top_creative': {
            'creative_id': top_creative[0] if top_creative else None,
            'reuse_count': top_creative[1] if top_creative else 0,
            'days_running': top_creative[2] if top_creative else 0,
            'signal_score': top_creative[3] if top_creative else 0,
        } if top_creative else None,
    }


def db_refresh_brand_intelligence(conn, display_name: str, competitor_id: str, niche: str = "fintech_lending", country_code: str = "IN"):
    """
    Idempotently refresh the brand_intelligence summary row for one brand.
    Merges metrics across ALL competitor_id aliases that map to the same brand
    (e.g. 'incred' and 'increed' both roll up into 'InCred'), so the summary is
    complete regardless of which collection key stored the ads.
    """
    from brand_config import get_canonical_brand_name, get_brand_db_keys

    cursor = conn.cursor()

    brand = get_canonical_brand_name(display_name)
    db_keys = get_brand_db_keys(display_name)
    key_list = list(db_keys) + [competitor_id.lower()]
    seen = set()
    key_list = [k for k in key_list if not (k in seen or seen.add(k))]

    placeholders = ", ".join(["%s"] * len(key_list))
    like_conds = " OR ".join(["competitor_id ILIKE %s"] * len(key_list))

    # active_ads is end-date/status aware (NOT COUNT(*) and NOT just the
    # is_active flag): an ad whose end_date has passed is NOT currently running.
    # Matches async IntelligenceService.is_ad_currently_active logic.
    active_cond = "((end_date IS NULL OR end_date >= NOW()) AND is_active)"

    # total_collected_ads = ALL rows; all other metrics over currently-active ads only
    cursor.execute(f"""
        SELECT
            COUNT(*) as total_collected,
            COUNT(CASE WHEN {active_cond} THEN 1 END) as active,
            COUNT(DISTINCT CASE WHEN {active_cond} THEN creative_id END) as unique_creatives,
            SUM(CASE WHEN {active_cond} THEN estimated_spend END) as est_total,
            COUNT(CASE WHEN {active_cond} THEN estimated_spend END) as est_counted,
            COUNT(CASE WHEN {active_cond} THEN actual_spend END) as actual_count,
            AVG(CASE WHEN {active_cond} THEN days_running END) as avg_days,
            MAX(CASE WHEN {active_cond} THEN days_running END) as max_days,
            AVG(CASE WHEN {active_cond} THEN high_signal_score END) as avg_score,
            MAX(CASE WHEN {active_cond} THEN high_signal_score END) as max_score,
            COUNT(CASE WHEN {active_cond} AND high_signal_creative THEN 1 END) as high_signal_count
        FROM competitor_ads_staging
        WHERE ({like_conds})
    """, tuple(key_list))
    row = cursor.fetchone()

    total_collected_ads = row[0] or 0
    active_ads = row[1] or 0
    inactive_ads = total_collected_ads - active_ads
    unique_creatives = row[2] or 0
    estimated_total_spend = round(float(row[3]), 2) if row[3] is not None else 0.0
    estimated_spend_ads_counted = row[4] or 0
    actual_spend_ads_count = row[5] or 0
    avg_days = round(float(row[6]), 1) if row[6] is not None else None
    max_days = row[7] if row[7] is not None else None
    avg_score = round(float(row[8]), 1) if row[8] is not None else None
    max_score = row[9] if row[9] is not None else None
    high_signal_count = row[10] or 0

    platforms = []
    top_ads_json = json.dumps([])
    top_ads_count = 0

    if active_ads > 0:
        cursor.execute(f"""
            SELECT DISTINCT jsonb_array_elements_text(platforms) as platform
            FROM competitor_ads_staging
            WHERE ({like_conds}) AND {active_cond} AND platforms IS NOT NULL
        """, tuple(key_list))
        platforms = sorted(r[0] for r in cursor.fetchall())

        # Top ads by derived high_signal_score — NOT Meta-reported performance data
        cursor.execute(f"""
            SELECT ad_id, creative_id, page_name, headline, cta_type, landing_url,
                   media_type, image_url, video_url, start_date, days_running,
                   platforms, creative_reuse_count, high_signal_score,
                   high_signal_creative, estimated_spend, actual_spend, ad_library_url
            FROM competitor_ads_staging
            WHERE ({like_conds}) AND {active_cond}
            ORDER BY high_signal_score DESC NULLS LAST, days_running DESC NULLS LAST
            LIMIT 10
        """, tuple(key_list))
        top_rows = cursor.fetchall()
        top_ads = []
        for i, r in enumerate(top_rows, start=1):
            top_ads.append({
                "rank": i,
                "ad_id": r[0],
                "creative_id": r[1],
                "page_name": r[2],
                "headline": r[3],
                "cta_type": r[4],
                "landing_url": r[5],
                "media_type": r[6],
                "image_url": r[7],
                "video_url": r[8],
                "start_date": r[9].isoformat() if r[9] else None,
                "days_running": r[10] if r[10] is not None else 1,
                "platforms": r[11] if isinstance(r[11], list) else None,
                "creative_reuse_count": r[12] or 1,
                "high_signal_score": r[13] or 0,
                "high_signal_creative": bool(r[14]),
                "estimated_spend": r[15],
                "actual_spend": r[16],
                "ad_library_url": r[17],
                "signal_note": (
                    "Ranked by derived high_signal_score (duration, creative reuse, "
                    "advertiser scale, platform breadth) — NOT Meta-reported performance data."
                ),
            })
        top_ads_json = json.dumps(top_ads)
        top_ads_count = len(top_ads)

    # Idempotent upsert on canonical brand name; adopt legacy alias-named rows
    cursor.execute("SELECT id FROM brand_intelligence WHERE brand = %s", (brand,))
    existing = cursor.fetchone()
    if not existing:
        alias_placeholders = ", ".join(["%s"] * len(key_list))
        cursor.execute(
            f"SELECT id FROM brand_intelligence WHERE brand ILIKE ANY(ARRAY[{alias_placeholders}])",
            tuple(key_list),
        )
        alias_row = cursor.fetchone()
        if alias_row:
            cursor.execute("UPDATE brand_intelligence SET brand = %s WHERE id = %s", (brand, alias_row[0]))
            existing = alias_row

    if existing:
        cursor.execute("""
            UPDATE brand_intelligence SET
                niche=%s, country_code=%s, total_collected_ads=%s, active_ads=%s, inactive_ads=%s,
                unique_creatives=%s, estimated_total_spend=%s, estimated_spend_ads_counted=%s,
                actual_spend_ads_count=%s, actual_spend_available=%s,
                avg_days_running=%s, max_days_running=%s,
                avg_high_signal_score=%s, max_high_signal_score=%s, high_signal_ads_count=%s,
                top_ads_count=%s, top_ads=%s, platforms=%s,
                last_collection_at=NOW(), updated_at=NOW()
            WHERE id=%s
        """, (
            niche, country_code, total_collected_ads, active_ads, inactive_ads,
            unique_creatives, estimated_total_spend, estimated_spend_ads_counted,
            actual_spend_ads_count, actual_spend_ads_count > 0,
            avg_days, max_days, avg_score, max_score, high_signal_count,
            top_ads_count, top_ads_json, json.dumps(platforms) if platforms else None,
            existing[0],
        ))
    else:
        cursor.execute("""
            INSERT INTO brand_intelligence (
                brand, niche, country_code, total_collected_ads, active_ads, inactive_ads,
                unique_creatives, estimated_total_spend, estimated_spend_ads_counted,
                actual_spend_ads_count, actual_spend_available,
                avg_days_running, max_days_running,
                avg_high_signal_score, max_high_signal_score, high_signal_ads_count,
                top_ads_count, top_ads, platforms, last_collection_at,
                created_at, updated_at
            ) VALUES (
                %s, %s, %s, %s, %s, %s,
                %s, %s, %s,
                %s, %s,
                %s, %s,
                %s, %s, %s,
                %s, %s, %s, NOW(),
                NOW(), NOW()
            )
        """, (
            brand, niche, country_code, total_collected_ads, active_ads, inactive_ads,
            unique_creatives, estimated_total_spend, estimated_spend_ads_counted,
            actual_spend_ads_count, actual_spend_ads_count > 0,
            avg_days, max_days, avg_score, max_score, high_signal_count,
            top_ads_count, top_ads_json, json.dumps(platforms) if platforms else None,
        ))
    conn.commit()
    return {
        "brand": brand,
        "total_collected_ads": total_collected_ads,
        "active_ads": active_ads,
        "inactive_ads": inactive_ads,
        "estimated_total_spend": estimated_total_spend,
        "top_ads_count": top_ads_count,
    }


def db_store_brand_resolution(conn, brand_name: str, page_id: str, page_name: str, confidence: float, status: str):
    """Store brand page resolution."""
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT id FROM brand_resolutions WHERE requested_brand = %s", (brand_name,))
        exists = cursor.fetchone()
        if exists:
            cursor.execute("""
                UPDATE brand_resolutions SET resolved_page_name=%s, resolved_page_id=%s, resolution_confidence=%s,
                resolution_reason=%s, resolution_status=%s, updated_at=NOW()
                WHERE requested_brand = %s
            """, (page_name, page_id, confidence, "Known page ID match", status, brand_name))
        else:
            cursor.execute("""
                INSERT INTO brand_resolutions (requested_brand, resolved_page_name, resolved_page_id, resolution_confidence,
                resolution_reason, resolution_status, niche, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, 'Lending', NOW(), NOW())
            """, (brand_name, page_name, page_id, confidence, "Known page ID match", status))
        conn.commit()
    except Exception as e:
        conn.rollback()
        print(f"    Warning: brand resolution store failed: {e}")


# ─────────────────────────────────────────────
# Scraper using sync Playwright
# ─────────────────────────────────────────────

KNOWN_PAGE_IDS = {
    "kreditbee":  "1782465895149044",
    "moneyview":  "401419066673564",
    "navi":       None,
    "fibe":       None,
    "kissht":     "1599502840289388",
    "cashe":      None,
    "stashfin":   "1628471944130730",
    "lendingkart": "765770623476125",
    "increed":    None,
    "loantap":    "1753185531593785",
    # IIFL Finance / Tata Capital competitors (page IDs verified against the
    # live Meta Ad Library; keys are the competitor_id used in the DB)
    "muthoot":     "266556213460081",   # ads run via "The Muthoot Group"
    "manappuram":  "189930561410127",
    "muthootfincorp": "100539832725517",  # ads via "Muthoot FinCorp ONE"
    "bajajhousing": "106889874092628",
    "rupeek":      "793835664054472",
    "bajajfinserv": "139731946049246",
    "piramal":     "288283578284787",
    "smfg":        "901296799967512",
    "adityabirla": "1755527671326923",  # ads via ABC housing page
}

LENDING_BRANDS = [
    ("KreditBee", "kreditbee"),
    ("Moneyview", "moneyview"),
    ("Navi", "navi"),
    ("Fibe", "fibe"),
    ("Kissht", "kissht"),
    ("CASHe", "cashe"),
    ("Stashfin", "stashfin"),
    ("Lendingkart", "lendingkart"),
    ("InCred", "increed"),
    ("LoanTap", "loantap"),
    # Direct competitors of IIFL Finance / Tata Capital
    ("Muthoot Finance", "muthoot"),
    ("Manappuram Finance", "manappuram"),
    ("Muthoot Fincorp", "muthootfincorp"),
    ("Bajaj Housing Finance", "bajajhousing"),
    ("Rupeek", "rupeek"),
    ("Bajaj Finserv", "bajajfinserv"),
    ("Piramal Finance", "piramal"),
    ("SMFG India Credit", "smfg"),
    ("Aditya Birla Finance", "adityabirla"),
]


KEYWORD_SEARCH_QUERIES = {
    "navi": "Navi Technologies",
    "fibe": "Fibe loan",
    "cashe": "CASHe",
    "increed": "InCred Financial",
    # Fallbacks only — all new brands have verified page IDs above.
    "muthoot": "Muthoot Finance",
    "manappuram": "Manappuram Finance",
    "muthootfincorp": "Muthoot Fincorp",
    "bajajhousing": "Bajaj Housing Finance",
    "bajajfinserv": "Bajaj Finserv",
    "piramal": "Piramal Finance",
    "smfg": "SMFG India Credit",
    "adityabirla": "Aditya Birla Finance",
}


def scrape_brand_sync(brand_name: str, competitor_id: str, page_id: str, max_ads: int = 50) -> List[Dict[str, Any]]:
    """Scrape ads for a single brand using sync Playwright."""
    from playwright.sync_api import sync_playwright
    import urllib.parse as _up

    ads = []
    base_url = "https://www.facebook.com/ads/library/"

    if not page_id:
        kw = KEYWORD_SEARCH_QUERIES.get(competitor_id, brand_name)
        strike_url = (
            f"{base_url}?active_status=active&ad_type=all&country=ALL"
            f"&q={_up.quote(kw)}&search_type=keyword_unordered"
            f"&sort_data[direction]=desc&sort_data[mode]=total_impressions"
        )
        print(f"  [Keyword fallback] Searching for '{kw}'")
    else:
        strike_url = (
            f"{base_url}?view_all_page_id={page_id}"
            f"&active_status=active&ad_type=all&country=ALL"
            f"&sort_by=creation_time_asc&media_type=all&search_type=page"
        )

    print(f"  Launching browser for {brand_name}...")

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            channel='chrome',
            args=['--disable-blink-features=AutomationControlled', '--no-sandbox'],
        )
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36",
            viewport={'width': 1920, 'height': 1080},
            locale='en-US',
            timezone_id='Asia/Kolkata',
        )
        context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
        page = context.new_page()

        try:
            print(f"  Navigating to Meta Ad Library...")
            page.goto(strike_url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(4000)

            start_time = time.time()
            ads_found = False
            while time.time() - start_time < 15:
                try:
                    see_details = page.locator('text="See ad details"')
                    if see_details.count() > 0:
                        ads_found = True
                        break
                except:
                    pass
                page.wait_for_timeout(500)

            if not ads_found:
                page.wait_for_timeout(5000)
                see_details = page.locator('text="See ad details"')
                if see_details.count() == 0:
                    print(f"  No ads found for {brand_name}")
                    return []

            total_cards = page.locator('text="See ad details"').count()
            print(f"  Found {total_cards} ad cards. Extracting top {min(total_cards, max_ads)}...")

            for i in range(min(total_cards, max_ads)):
                try:
                    btn = page.locator('text="See ad details"').nth(i)
                    try:
                        btn.scroll_into_view_if_needed(timeout=1000)
                    except:
                        pass

                    card = btn.locator('xpath=ancestor::div[contains(., "Library ID:")][1]')
                    raw_text = card.inner_text(timeout=3000)

                    # Library ID
                    lib_match = re.search(r"Library ID:\s*(\d+)", raw_text)
                    library_id = lib_match.group(1) if lib_match else None

                    # Start date
                    date_match = re.search(r"Started running on\s+([^\n]+)", raw_text)
                    start_date = date_match.group(1).strip() if date_match else "N/A"

                    # Page name
                    page_name = "Unknown"
                    if "Sponsored" in raw_text:
                        parts = raw_text.split("Sponsored")
                        before_lines = [l.strip() for l in parts[0].split("\n") if l.strip() and "Library ID:" not in l and "Active" not in l and "Inactive" not in l]
                        if before_lines:
                            page_name = before_lines[-1]

                    # Ad copy
                    copy = "N/A"
                    if "Sponsored" in raw_text:
                        parts = raw_text.split("Sponsored")
                        if len(parts) > 1:
                            after = parts[1].strip().split("\n")
                            copy_lines = []
                            for line in after:
                                ls = line.strip()
                                if not ls:
                                    continue
                                if ls in ["Install Now", "Shop Now", "Learn More", "Apply Now", "Sign Up", "Download"]:
                                    break
                                if re.search(r'^[A-Z0-9\.\-]+\.(COM|ORG|NET|CO|IO|APP|SHOP)', ls, re.I):
                                    break
                                copy_lines.append(ls)
                            copy = " ".join(copy_lines) if copy_lines else "N/A"

                    # CTA
                    cta_match = re.search(
                        r'\b(Sign up|Shop now|Learn more|Install now|Download|Apply now|Book now|Contact us|Send message|Get offer|Watch more|Subscribe)\b',
                        raw_text, re.I
                    )
                    cta = cta_match.group(1).strip() if cta_match else "Learn More"

                    # Days running
                    days_running = None
                    if start_date != "N/A":
                        try:
                            dt = datetime.strptime(start_date, "%d %b %Y")
                            days_running = (datetime.now() - dt).days
                        except:
                            pass

                    # Platforms
                    platforms = []
                    for kw in ["Facebook", "Instagram", "Messenger", "Audience Network"]:
                        if kw in raw_text:
                            platforms.append(kw)

                    # Landing page
                    landing_page = "N/A"
                    links = card.locator('a')
                    for k in range(links.count()):
                        try:
                            href = links.nth(k).get_attribute('href')
                            if href and ("l.facebook.com" in href or (href.startswith("http") and "facebook.com/ads/library" not in href)):
                                if "facebook.com/help" in href or "facebook.com/policies" in href:
                                    continue
                                landing_page = href
                                if "l.facebook.com" in href:
                                    break
                        except:
                            pass

                    # Media type
                    media_type = "image"
                    if "playing this video" in raw_text.lower() or "trouble with" in raw_text.lower() or card.locator('video').count() > 0:
                        media_type = "video"

                    # Creative URL
                    creative_url = ""
                    imgs = card.locator('img')
                    for m in range(imgs.count()):
                        try:
                            src = imgs.nth(m).get_attribute('src')
                            if src and src.startswith("http") and "_s60x60_" not in src and "p50x50" not in src:
                                creative_url = src
                                break
                        except:
                            pass

                    ad = {
                        "library_id": library_id,
                        "page_name": page_name,
                        "start_date": start_date,
                        "days_running": days_running,
                        "copy": copy,
                        "cta_text": cta,
                        "platforms": platforms,
                        "landing_page": landing_page,
                        "ad_creative_url": creative_url,
                        "media_type": media_type,
                    }
                    ads.append(ad)

                    if (i + 1) % 10 == 0:
                        print(f"    ... extracted {i + 1}/{min(total_cards, max_ads)}")

                except Exception as e:
                    print(f"    Card {i+1} extraction error: {e}")
                    continue

        except Exception as e:
            print(f"  Error scraping {brand_name}: {e}")
        finally:
            browser.close()

    return ads


# ─────────────────────────────────────────────
# Main collection pipeline
# ─────────────────────────────────────────────

def main():
    print("=" * 70)
    print("SPOTNXT LENDING BRANDS INTELLIGENCE COLLECTION")
    print("=" * 70)
    print(f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"Brands: {len(LENDING_BRANDS)}")
    print()

    # Phase 1: DB setup
    print("Phase 1: Database Setup")
    print("-" * 40)
    conn = get_db_conn()
    db_init_columns(conn)
    print("  Database columns ready")
    conn.close()
    print()

    # Phase 2: Scrape all brands (per-brand connections to avoid aborted tx cascade)
    print("Phase 2: Scraping Meta Ad Library")
    print("-" * 40)

    results = {}
    total_ads = 0
    total_errors = 0
    all_durations = []
    all_scrape_times = []
    all_db_times = []
    errors_429 = 0
    errors_403 = 0
    retries = 0

    for display_name, cid in LENDING_BRANDS:
        page_id = KNOWN_PAGE_IDS.get(cid)

        brand_start = time.time()
        search_mode = f"page_id={page_id}" if page_id else f"keyword='{KEYWORD_SEARCH_QUERIES.get(cid, display_name)}'"
        print(f"\n{display_name} ({search_mode}):")

        try:
            scrape_start = time.time()
            ads = scrape_brand_sync(display_name, cid, page_id, max_ads=50)
            scrape_duration = time.time() - scrape_start

            all_scrape_times.append(scrape_duration)

            if ads:
                # Use a FRESH connection per brand for DB operations
                db_start = time.time()
                db_conn = get_db_conn()
                try:
                    for ad in ads:
                        db_upsert_ad(db_conn, ad, display_name, cid)
                    db_compute_creative_reuse(db_conn, cid)
                    db_compute_signal_scores(db_conn, cid)

                    # Brand-level intelligence summary (idempotent upsert)
                    brand_intel = db_refresh_brand_intelligence(db_conn, display_name, cid)

                    first_page_name = ads[0].get('page_name', display_name) if ads else display_name
                    resolution_status = 'CONFIRMED' if page_id else 'REVIEW'
                    resolution_confidence = 1.0 if page_id else 0.6
                    db_store_brand_resolution(db_conn, cid, page_id or 'keyword_search', first_page_name, resolution_confidence, resolution_status)

                    summary = db_get_brand_summary(db_conn, cid)
                finally:
                    db_conn.close()
                db_duration = time.time() - db_start
                all_db_times.append(db_duration)

                brand_duration = time.time() - brand_start
                all_durations.append(brand_duration)

                results[cid] = {
                    'display_name': display_name,
                    'page_id': page_id,
                    'ads_scraped': len(ads),
                    'duration_sec': round(brand_duration, 1),
                    'scrape_sec': round(scrape_duration, 1),
                    'db_sec': round(db_duration, 1),
                    'summary': summary,
                    'brand_intelligence': brand_intel,
                    'status': 'SUCCESS',
                }

                total_ads += len(ads)

                print(f"  {len(ads)} ads stored | scrape={scrape_duration:.1f}s db={db_duration:.1f}s total={brand_duration:.1f}s")
                print(f"    Creatives: {summary['unique_creatives']} unique | Max reuse: {summary['max_reuse']}")
                print(f"    Days: avg={summary['avg_days']} max={summary['max_days']}")
                print(f"    High-signal: {summary['high_signal_count']} | Max score: {summary['max_score']}")
                print(f"    Platforms: {', '.join(summary['platforms']) if summary['platforms'] else 'None detected'}")
                print(f"    Brand summary: {brand_intel['active_ads']} active ads | est. total spend {brand_intel['estimated_total_spend']} | top ads stored: {brand_intel['top_ads_count']}")
            else:
                # No ads this run — still refresh the summary so zero coverage
                # is recorded explicitly rather than left stale or missing.
                db_conn = get_db_conn()
                try:
                    brand_intel = db_refresh_brand_intelligence(db_conn, display_name, cid)
                finally:
                    db_conn.close()

                brand_duration = time.time() - brand_start
                all_durations.append(brand_duration)
                results[cid] = {
                    'display_name': display_name,
                    'page_id': page_id,
                    'ads_scraped': 0,
                    'duration_sec': round(brand_duration, 1),
                    'scrape_sec': round(scrape_duration, 1),
                    'brand_intelligence': brand_intel,
                    'status': 'NO_ADS',
                }
                print(f"  No ads extracted")
                print(f"    Brand summary: 0 active ads | est. total spend {brand_intel['estimated_total_spend']} | zero-ads row refreshed")

        except Exception as e:
            brand_duration = time.time() - brand_start
            all_durations.append(brand_duration)
            err_msg = str(e)
            if '429' in err_msg:
                errors_429 += 1
            if '403' in err_msg:
                errors_403 += 1
            results[cid] = {
                'display_name': display_name,
                'page_id': page_id,
                'ads_scraped': 0,
                'duration_sec': round(brand_duration, 1),
                'status': f'ERROR: {e}',
            }
            print(f"  Error: {e}")
            total_errors += 1

    # Phase 3: Results Summary
    print()
    print("=" * 70)
    print("COLLECTION RESULTS")
    print("=" * 70)

    successful = [r for r in results.values() if r['status'] == 'SUCCESS']

    print(f"\nBrands processed: {len(results)}/{len(LENDING_BRANDS)}")
    print(f"Successful: {len(successful)}")
    print(f"Errors: {total_errors}")
    print(f"Total ads collected: {total_ads}")

    # Performance metrics
    print(f"\n--- Performance Metrics ---")
    total_runtime = sum(all_durations)
    print(f"  Total runtime: {total_runtime:.1f}s ({total_runtime/60:.1f} min)")
    if all_durations:
        print(f"  Average brand duration: {sum(all_durations)/len(all_durations):.1f}s")
        print(f"  Max brand duration: {max(all_durations):.1f}s")
        sorted_durations = sorted(all_durations)
        p95_idx = int(len(sorted_durations) * 0.95)
        print(f"  P95 brand duration: {sorted_durations[min(p95_idx, len(sorted_durations)-1)]:.1f}s")
    if total_runtime > 0:
        print(f"  Brands/minute: {len(successful)/(total_runtime/60):.2f}")
    if total_ads > 0 and total_runtime > 0:
        print(f"  Ads/minute: {total_ads/(total_runtime/60):.0f}")
    if all_scrape_times:
        total_scrape = sum(all_scrape_times)
        print(f"  Total scrape time: {total_scrape:.1f}s ({total_scrape/total_runtime*100:.0f}% of total)")
    if all_db_times:
        total_db = sum(all_db_times)
        print(f"  Total DB time: {total_db:.1f}s ({total_db/total_runtime*100:.0f}% of total)")
    print(f"  429 errors: {errors_429}")
    print(f"  403 errors: {errors_403}")
    print(f"  Retries: {retries}")
    print(f"  Failures: {total_errors}")

    # Brand-level table
    print(f"\n{'Brand':<15} {'Ads':>5} {'Crtv':>5} {'AvgD':>6} {'MaxD':>6} {'HiSig':>6} {'Sco':>4} {'Scrp':>6} {'DB':>5} {'Status'}")
    print("-" * 90)
    for cid, data in results.items():
        s = data.get('summary', {})
        print(f"{data['display_name']:<15} {data['ads_scraped']:>5} {s.get('unique_creatives', 0):>5} {s.get('avg_days', 0):>6.0f} {s.get('max_days', 0):>6} {s.get('high_signal_count', 0):>6} {s.get('max_score', 0):>4} {data.get('scrape_sec', 0):>5.1f}s {data.get('db_sec', 0):>4.1f}s {data['status'][:8]}")

    # Top ads per brand
    print(f"\n{'='*70}")
    print("TOP/HIGH-SIGNAL ADS PER BRAND")
    print(f"{'='*70}")

    try:
        conn2 = get_db_conn()
        cursor = conn2.cursor()

        for display_name, cid in LENDING_BRANDS:
            cursor.execute("""
                SELECT ad_id, ad_copy_text, days_running, creative_reuse_count, high_signal_score, cta_type
                FROM competitor_ads_staging
                WHERE competitor_id = %s AND is_active = true
                ORDER BY high_signal_score DESC NULLS LAST
                LIMIT 3
            """, (cid,))
            top = cursor.fetchall()

            if top:
                print(f"\n{display_name}:")
                for ad_id, copy, days, reuse, score, cta in top:
                    copy_preview = (copy[:60] + '...') if copy and len(copy) > 60 else (copy or 'N/A')
                    print(f"  Score={score or 0:3d} | Days={days or 0:3d} | Reuse={reuse or 0:2d} | CTA={cta or 'N/A'}")
                    print(f"    \"{copy_preview}\"")

        conn2.close()
    except Exception as e:
        print(f"  Warning: Could not fetch top ads: {e}")

    print(f"\n{'='*70}")
    print("COLLECTION COMPLETE")
    print(f"{'='*70}")

    return results


if __name__ == "__main__":
    main()
