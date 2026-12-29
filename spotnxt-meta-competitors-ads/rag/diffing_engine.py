"""
Section 9: Refresh Cadence & Competitor Ad Diffing Engine.

Handles snapshot diffing per competitor:
- New ads -> trigger staging insert & tagging pass.
- Still-active ads -> update last_seen, recalculate days_active & longevity_tier.
- No-longer-active ads -> mark is_active=False, down-weight staleness.
- Next refresh scheduling based on competitor priority and niche.
"""

from datetime import datetime, timedelta
from typing import List, Dict, Any, Tuple


def compute_next_refresh_schedule(
    priority_level: str = "standard",
    niche_type: str = "dtc_ecommerce"
) -> Tuple[int, datetime]:
    """
    Calculates refresh interval in days and next scheduled execution timestamp.
    Section 9 Cadence overrides:
    - High-priority competitor (client's direct rival): 3 days.
    - Fast-cycling niche (DTC / e-commerce): 7 days (or 3 if high priority).
    - Slow-cycling niche (B2B, high-ticket): 14 to 30 days.
    - Low-priority / background: 14 days.
    """
    p_lower = (priority_level or "standard").lower()
    n_lower = (niche_type or "dtc_ecommerce").lower()

    if "high" in p_lower or "rival" in p_lower:
        interval_days = 3
    elif "slow" in n_lower or "b2b" in n_lower or "local" in n_lower:
        interval_days = 14 if "low" not in p_lower else 30
    elif "low" in p_lower:
        interval_days = 14
    else:
        interval_days = 7  # Default 7-day refresh cycle

    next_refresh = datetime.utcnow() + timedelta(days=interval_days)
    return interval_days, next_refresh


def diff_scraped_ads_against_db(
    scraped_ads: List[Dict[str, Any]],
    existing_db_ads: List[Dict[str, Any]]
) -> Dict[str, List[Dict[str, Any]]]:
    """
    Diffs fresh scraped ad items against existing database records.

    Returns dict containing:
    - "new_ads": Scraped ads not currently in DB
    - "still_active_ads": Existing ads that remain active in latest scrape
    - "vanished_ads": Existing active ads in DB that were missing in latest scrape
    """
    existing_by_id = {ad["ad_id"]: ad for ad in existing_db_ads}
    scraped_by_id = {ad["ad_id"]: ad for ad in scraped_ads if ad.get("ad_id")}

    new_ads = []
    still_active_ads = []

    for ad_id, scraped_ad in scraped_by_id.items():
        if ad_id not in existing_by_id:
            new_ads.append(scraped_ad)
        else:
            existing = existing_by_id[ad_id]
            # Merge updated fields
            updated_item = dict(existing)
            updated_item["last_seen"] = datetime.utcnow()
            updated_item["is_active"] = True
            still_active_ads.append(updated_item)

    vanished_ads = []
    for ad_id, existing in existing_by_id.items():
        if ad_id not in scraped_by_id and existing.get("is_active", True):
            vanished_item = dict(existing)
            vanished_item["is_active"] = False
            vanished_item["staleness_weight"] = 0.5
            vanished_ads.append(vanished_item)

    return {
        "new_ads": new_ads,
        "still_active_ads": still_active_ads,
        "vanished_ads": vanished_ads,
    }
