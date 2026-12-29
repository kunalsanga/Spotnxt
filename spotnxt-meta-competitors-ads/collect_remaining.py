#!/usr/bin/env python3
"""
Re-collect the 4 brands that had incorrect page IDs or no data.
Uses the same infrastructure as collect_lending_brands.py.
"""
import sys, os, time, json, hashlib, re
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List
from collections import defaultdict

os.chdir(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.getcwd())

import psycopg
from config import settings

# Reuse the shared brand-level summary logic from the main collection script
from collect_lending_brands import db_refresh_brand_intelligence

def get_db_conn():
    return psycopg.connect(settings.COMPETITOR_DB_URL, sslmode="require")


KNOWN_PAGE_IDS = {
    "cashe":    "593942917428595",    # CASHeApp
    "fibe":     "1024070820978879",   # Fibe.India
    "increed":  "282556805489633",    # InCred Finance
    "loantap":  "1753185531593785",   # LoanTap.in
    "lendingkart": "765770623476125", # Lendingkart
}

REMAINING_BRANDS = [
    ("CASHe", "cashe"),
    ("Fibe", "fibe"),
    ("InCred", "increed"),
    ("LoanTap", "loantap"),
    ("Lendingkart", "lendingkart"),
]

def db_upsert_ad(conn, ad_data, brand_name, competitor_id):
    cursor = conn.cursor()
    ad_id = str(ad_data.get('library_id') or ad_data.get('ad_id', ''))
    if not ad_id or not ad_id.isdigit():
        slug = re.sub(r'[\W_]+', '', brand_name.lower())
        c_hash = hashlib.md5(f"{brand_name}_{ad_data.get('copy', '')}".encode()).hexdigest()[:10]
        ad_id = f"{slug}_{c_hash}"

    cursor.execute("SELECT id FROM competitor_ads_staging WHERE ad_id = %s", (ad_id,))
    existing = cursor.fetchone()

    start_date_raw = ad_data.get('start_date', 'N/A')
    start_date = None
    days_running = ad_data.get('days_running') or 1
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
    if landing_url == 'N/A': landing_url = None
    cta = ad_data.get('cta_text', 'Learn More')
    if cta == 'N/A': cta = 'Learn More'

    min_daily, max_daily = 500, 5000
    est_min = min_daily * max(1, days_running)
    est_max = max_daily * max(1, days_running)
    est_mid = (est_min + est_max) / 2

    ad_library_url = f"https://www.facebook.com/ads/library/?id={ad_id}" if ad_id.isdigit() else None
    page_name = ad_data.get('page_name', brand_name)
    if page_name == 'Unknown': page_name = brand_name
    primary_text = ad_data.get('copy', '') or ''
    if primary_text == 'N/A': primary_text = ''

    try:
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
    except Exception as e:
        conn.rollback()
        raise
    return ad_id


def db_compute_creative_reuse(conn, competitor_id):
    cursor = conn.cursor()
    cursor.execute("""
        SELECT ad_id, creative_id FROM competitor_ads_staging
        WHERE competitor_id = %s AND is_active = true AND creative_id IS NOT NULL
    """, (competitor_id,))
    rows = cursor.fetchall()
    if not rows: return
    groups = defaultdict(list)
    for ad_id, cid in rows:
        groups[cid].append(ad_id)
    for cid, ad_ids in groups.items():
        count = len(ad_ids)
        for aid in ad_ids:
            cursor.execute("UPDATE competitor_ads_staging SET creative_reuse_count = %s WHERE ad_id = %s", (count, aid))
    conn.commit()


def db_compute_signal_scores(conn, competitor_id):
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM competitor_ads_staging WHERE competitor_id = %s AND is_active = true", (competitor_id,))
    adv_count = cursor.fetchone()[0]
    cursor.execute("SELECT ad_id, days_running, creative_reuse_count, platform_count FROM competitor_ads_staging WHERE competitor_id = %s AND is_active = true", (competitor_id,))
    ads = cursor.fetchall()
    for ad_id, days, reuse, plat_count in ads:
        days = days or 1; reuse = reuse or 1; plat_count = plat_count or 0
        score = 0; reasons = []
        if days >= 90: score += 30; reasons.append(f"running {days} days (very long)")
        elif days >= 30: score += 21; reasons.append(f"running {days} days (long)")
        elif days >= 14: score += 12; reasons.append(f"running {days} days")
        elif days >= 7: score += 6; reasons.append(f"running {days} days")
        if reuse >= 10: score += 25; reasons.append(f"creative reused {reuse} times (very high)")
        elif reuse >= 5: score += 17; reasons.append(f"creative reused {reuse} times")
        elif reuse >= 2: score += 8; reasons.append(f"creative reused {reuse} times")
        if adv_count >= 50: score += 20; reasons.append(f"advertiser has {adv_count} active ads (very large)")
        elif adv_count >= 20: score += 14; reasons.append(f"advertiser has {adv_count} active ads")
        elif adv_count >= 5: score += 8; reasons.append(f"advertiser has {adv_count} active ads")
        if plat_count >= 3: score += 10; reasons.append(f"present on {plat_count} platforms")
        elif plat_count >= 2: score += 6; reasons.append(f"present on {plat_count} platforms")
        score = min(100, max(0, score))
        is_high = False
        if days >= 30 and reuse >= 3: is_high = True; reasons.append(f"long-running ({days}d) with high reuse ({reuse}x)")
        if days >= 30 and adv_count >= 20: is_high = True; reasons.append(f"long-running ({days}d) with large advertiser scale")
        if reuse >= 10: is_high = True; reasons.append(f"very high creative reuse ({reuse}x)")
        cursor.execute("UPDATE competitor_ads_staging SET high_signal_score=%s, signal_reasons=%s, high_signal_creative=%s, advertiser_active_ad_count=%s WHERE ad_id=%s",
                       (score, json.dumps(reasons), is_high, adv_count, ad_id))
    conn.commit()


def db_store_brand_resolution(conn, brand_name, page_id, page_name, confidence, status):
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM brand_resolutions WHERE requested_brand = %s", (brand_name,))
    exists = cursor.fetchone()
    if exists:
        cursor.execute("UPDATE brand_resolutions SET resolved_page_name=%s, resolved_page_id=%s, resolution_confidence=%s, resolution_reason=%s, resolution_status=%s, updated_at=NOW() WHERE requested_brand=%s",
                       (page_name, page_id, confidence, "Known page ID match", status, brand_name))
    else:
        cursor.execute("INSERT INTO brand_resolutions (requested_brand, resolved_page_name, resolved_page_id, resolution_confidence, resolution_reason, resolution_status, niche, created_at, updated_at) VALUES (%s,%s,%s,%s,%s,%s,'Lending',NOW(),NOW())",
                       (brand_name, page_name, page_id, confidence, "Known page ID match", status))
    conn.commit()


def scrape_brand_sync(brand_name, page_id, max_ads=50):
    from playwright.sync_api import sync_playwright
    ads = []
    strike_url = (
        f"https://www.facebook.com/ads/library/?view_all_page_id={page_id}"
        f"&active_status=active&ad_type=all&country=ALL"
        f"&sort_by=creation_time_asc&media_type=all&search_type=page"
    )
    print(f"  Launching browser...")
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, channel='chrome',
            args=['--disable-blink-features=AutomationControlled', '--no-sandbox'])
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36",
            viewport={'width': 1920, 'height': 1080})
        context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
        page = context.new_page()
        try:
            page.goto(strike_url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(4000)
            start_time = time.time()
            while time.time() - start_time < 15:
                if page.locator('text="See ad details"').count() > 0: break
                page.wait_for_timeout(500)
            else:
                page.wait_for_timeout(5000)

            total_cards = page.locator('text="See ad details"').count()
            if total_cards == 0:
                print(f"  No ads found")
                return []

            print(f"  Found {total_cards} ad cards. Extracting top {min(total_cards, max_ads)}...")
            for i in range(min(total_cards, max_ads)):
                try:
                    btn = page.locator('text="See ad details"').nth(i)
                    try: btn.scroll_into_view_if_needed(timeout=1000)
                    except: pass
                    card = btn.locator('xpath=ancestor::div[contains(., "Library ID:")][1]')
                    raw_text = card.inner_text(timeout=3000)

                    lib_match = re.search(r"Library ID:\s*(\d+)", raw_text)
                    library_id = lib_match.group(1) if lib_match else None
                    date_match = re.search(r"Started running on\s+([^\n]+)", raw_text)
                    start_date = date_match.group(1).strip() if date_match else "N/A"

                    page_name = "Unknown"
                    if "Sponsored" in raw_text:
                        parts = raw_text.split("Sponsored")
                        before = [l.strip() for l in parts[0].split("\n") if l.strip() and "Library ID:" not in l and "Active" not in l and "Inactive" not in l]
                        if before: page_name = before[-1]

                    copy = "N/A"
                    if "Sponsored" in raw_text:
                        parts = raw_text.split("Sponsored")
                        if len(parts) > 1:
                            copy_lines = []
                            for line in parts[1].strip().split("\n"):
                                ls = line.strip()
                                if not ls: continue
                                if ls in ["Install Now","Shop Now","Learn More","Apply Now","Sign Up","Download"]: break
                                if re.search(r'^[A-Z0-9\.\-]+\.(COM|ORG|NET|CO|IO|APP|SHOP)', ls, re.I): break
                                copy_lines.append(ls)
                            copy = " ".join(copy_lines) if copy_lines else "N/A"

                    cta_match = re.search(r'\b(Sign up|Shop now|Learn more|Install now|Download|Apply now|Book now|Contact us|Send message|Get offer|Watch more|Subscribe)\b', raw_text, re.I)
                    cta = cta_match.group(1).strip() if cta_match else "Learn More"

                    days_running = None
                    if start_date != "N/A":
                        try:
                            dt = datetime.strptime(start_date, "%d %b %Y")
                            days_running = (datetime.now() - dt).days
                        except: pass

                    platforms = []
                    for kw in ["Facebook", "Instagram", "Messenger", "Audience Network"]:
                        if kw in raw_text: platforms.append(kw)

                    landing_page = "N/A"
                    links = card.locator('a')
                    for k in range(links.count()):
                        try:
                            href = links.nth(k).get_attribute('href')
                            if href and ("l.facebook.com" in href or (href.startswith("http") and "facebook.com/ads/library" not in href)):
                                if "facebook.com/help" in href or "facebook.com/policies" in href: continue
                                landing_page = href
                                if "l.facebook.com" in href: break
                        except: pass

                    media_type = "image"
                    if "playing this video" in raw_text.lower() or "trouble with" in raw_text.lower() or card.locator('video').count() > 0:
                        media_type = "video"

                    creative_url = ""
                    imgs = card.locator('img')
                    for m in range(imgs.count()):
                        try:
                            src = imgs.nth(m).get_attribute('src')
                            if src and src.startswith("http") and "_s60x60_" not in src and "p50x50" not in src:
                                creative_url = src; break
                        except: pass

                    ads.append({
                        "library_id": library_id, "page_name": page_name,
                        "start_date": start_date, "days_running": days_running,
                        "copy": copy, "cta_text": cta, "platforms": platforms,
                        "landing_page": landing_page, "ad_creative_url": creative_url,
                        "media_type": media_type,
                    })
                    if (i+1) % 10 == 0:
                        print(f"    ... extracted {i+1}/{min(total_cards, max_ads)}")
                except Exception as e:
                    print(f"    Card {i+1} error: {e}")
                    continue
        except Exception as e:
            print(f"  Error: {e}")
        finally:
            browser.close()
    return ads


def main():
    print("=" * 70)
    print("RE-COLLECT REMAINING BRANDS (corrected page IDs)")
    print("=" * 70)
    results = {}
    total_ads = 0

    for display_name, cid in REMAINING_BRANDS:
        page_id = KNOWN_PAGE_IDS.get(cid)
        brand_start = time.time()
        print(f"\n{display_name} (page_id={page_id}):")

        try:
            scrape_start = time.time()
            ads = scrape_brand_sync(display_name, page_id, max_ads=50)
            scrape_duration = time.time() - scrape_start

            if ads:
                db_start = time.time()
                conn = get_db_conn()
                try:
                    for ad in ads:
                        db_upsert_ad(conn, ad, display_name, cid)
                    db_compute_creative_reuse(conn, cid)
                    db_compute_signal_scores(conn, cid)

                    # Brand-level intelligence summary (idempotent upsert)
                    db_refresh_brand_intelligence(conn, display_name, cid)

                    first_page = ads[0].get('page_name', display_name)
                    db_store_brand_resolution(conn, cid, page_id, first_page, 1.0, 'CONFIRMED')
                finally:
                    conn.close()
                db_duration = time.time() - db_start
                brand_duration = time.time() - brand_start

                # Get summary
                sconn = get_db_conn()
                scur = sconn.cursor()
                scur.execute("SELECT COUNT(*), COUNT(DISTINCT creative_id), MAX(creative_reuse_count), AVG(days_running), MAX(days_running), COUNT(CASE WHEN high_signal_creative THEN 1 END), MAX(high_signal_score) FROM competitor_ads_staging WHERE competitor_id=%s AND is_active=true", (cid,))
                row = scur.fetchone()
                sconn.close()

                results[cid] = {
                    'display_name': display_name, 'ads': len(ads),
                    'creatives': row[1] if row else 0, 'max_reuse': row[2] if row else 0,
                    'avg_days': round(float(row[3] or 0), 1), 'max_days': row[4] if row else 0,
                    'high_signal': row[5] if row else 0, 'max_score': row[6] if row else 0,
                    'duration': round(brand_duration, 1), 'status': 'SUCCESS',
                }
                total_ads += len(ads)
                print(f"  {len(ads)} ads | scrape={scrape_duration:.1f}s db={db_duration:.1f}s total={brand_duration:.1f}s")
                print(f"    Creatives: {row[1]} | Max reuse: {row[2]} | Days avg={round(float(row[3] or 0),1)} max={row[4]}")
                print(f"    High-signal: {row[5]} | Max score: {row[6]}")
            else:
                brand_duration = time.time() - brand_start
                results[cid] = {'display_name': display_name, 'ads': 0, 'duration': round(brand_duration, 1), 'status': 'NO_ADS'}
                print(f"  No active ads found for {display_name}")

        except Exception as e:
            brand_duration = time.time() - brand_start
            results[cid] = {'display_name': display_name, 'ads': 0, 'duration': round(brand_duration, 1), 'status': f'ERROR: {e}'}
            print(f"  Error: {e}")

    # Summary
    print(f"\n{'='*70}")
    print("RESULTS SUMMARY")
    print(f"{'='*70}")
    total_runtime = sum(r['duration'] for r in results.values())
    print(f"\nTotal runtime: {total_runtime:.1f}s | Brands: {len(results)} | Ads collected: {total_ads}")
    print(f"\n{'Brand':<15} {'Ads':>5} {'Crtv':>5} {'AvgD':>6} {'MaxD':>6} {'HiSig':>5} {'Sco':>4} {'Time':>6} {'Status'}")
    print("-" * 70)
    for cid, r in results.items():
        print(f"{r['display_name']:<15} {r['ads']:>5} {r.get('creatives',0):>5} {r.get('avg_days',0):>6.0f} {r.get('max_days',0):>6} {r.get('high_signal',0):>5} {r.get('max_score',0):>4} {r['duration']:>5.1f}s {r['status']}")

    # Show top ads
    print(f"\n{'='*70}")
    print("TOP ADS")
    print(f"{'='*70}")
    conn = get_db_conn()
    cur = conn.cursor()
    for display_name, cid in REMAINING_BRANDS:
        cur.execute("""
            SELECT ad_id, ad_copy_text, days_running, creative_reuse_count, high_signal_score, cta_type, page_name
            FROM competitor_ads_staging WHERE competitor_id=%s AND is_active=true
            ORDER BY high_signal_score DESC NULLS LAST LIMIT 3
        """, (cid,))
        top = cur.fetchall()
        if top:
            print(f"\n{display_name}:")
            for ad_id, copy, days, reuse, score, cta, pname in top:
                cp = (copy[:55] + '...') if copy and len(copy) > 55 else (copy or 'N/A')
                print(f"  Score={score or 0:3d} | Days={days or 0:3d} | Reuse={reuse or 0:2d} | {pname}")
                print(f"    CTA={cta or 'N/A'} | \"{cp}\"")
        else:
            print(f"\n{display_name}: No active ads")
    conn.close()

    print(f"\n{'='*70}")
    print("RE-COLLECTION COMPLETE")
    print(f"{'='*70}")


if __name__ == "__main__":
    main()
