"""
Section 8: Sampling Strategy — Relative Percentile Selection Engine.

Calculates relative longevity tiers and selects top winning ad candidates per competitor:
1. Primary rule: Top 20-25% percentile within competitor's own active ad set (by days_active).
2. Minimum data floor: Fallback to absolute floor (days_active >= 14) if < 10 active ads.
3. Cap per competitor: Max 15-20 winning ads ceiling to prevent dominant flooding.
4. Minimum observation window: Minimum 7 days active before qualifying.
5. Longevity tier classification: short_lived_test / validated / evergreen.
"""

import math
from typing import List, Dict, Any, Tuple


def classify_longevity_tier(days_active: int, percentile_rank: float) -> str:
    """
    Classifies an ad into longevity tiers based on relative percentile rank:
    - evergreen: top 20% longest running (percentile >= 0.80) or days_active >= 45
    - validated: 50th to 80th percentile or days_active >= 14
    - short_lived_test: below 50th percentile or days_active < 14
    """
    if percentile_rank >= 0.80 or days_active >= 45:
        return "evergreen"
    elif percentile_rank >= 0.50 or days_active >= 14:
        return "validated"
    else:
        return "short_lived_test"


def select_winning_ads_for_competitor(
    ads: List[Dict[str, Any]],
    top_percentile: float = 0.25,
    min_ads_for_percentile: int = 10,
    min_days_floor: int = 14,
    min_observation_window: int = 7,
    max_winning_ads_cap: int = 20,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Selects qualifying winning ads for tagging and assigns longevity_tier to ALL ads.

    Returns:
        Tuple[winning_ads, all_ads_with_tiers]
    """
    if not ads:
        return [], []

    # Filter out unobserved ads (< min_observation_window) for percentile calculation if possible
    valid_ads = []
    for ad in ads:
        days = ad.get("days_active", 1)
        # clone dict to avoid unintended side-effects
        item = dict(ad)
        item["days_active"] = days
        valid_ads.append(item)

    # Sort descending by days_active
    sorted_ads = sorted(valid_ads, key=lambda x: x["days_active"], reverse=True)
    total_count = len(sorted_ads)

    # Compute percentile ranks & longevity tiers for all ads
    processed_ads = []
    for rank_idx, ad in enumerate(sorted_ads):
        # Rank 0 is top (percentile 1.0)
        percentile = (total_count - rank_idx) / total_count if total_count > 0 else 1.0
        tier = classify_longevity_tier(ad["days_active"], percentile)
        ad["percentile_rank"] = round(percentile, 2)
        ad["longevity_tier"] = tier
        processed_ads.append(ad)

    # Filter candidates eligible for winning RAG tagging:
    # Rule 4: Minimum observation window (at least 7 days active)
    eligible_candidates = [
        ad for ad in processed_ads if ad["days_active"] >= min_observation_window
    ]

    if not eligible_candidates:
        return [], processed_ads

    # Rule 1 & Rule 2: Percentile vs Floor fallback
    if total_count >= min_ads_for_percentile:
        # Top percentile selection
        target_count = max(1, math.ceil(len(eligible_candidates) * top_percentile))
        selected = eligible_candidates[:target_count]
    else:
        # Fallback to absolute floor (active >= 14 days)
        selected = [ad for ad in eligible_candidates if ad["days_active"] >= min_days_floor]
        if not selected and eligible_candidates:
            # Pick highest single ad if none reach 14 days
            selected = eligible_candidates[:1]

    # Rule 3: Cap per competitor (max 15-20 ads)
    if len(selected) > max_winning_ads_cap:
        selected = selected[:max_winning_ads_cap]

    return selected, processed_ads
