# services/recommendation_engine.py
"""
Audit-Based Recommendation Engine

Analyzes audit results and current Meta campaign settings to generate
field-level recommendations. Each recommendation shows the current value
vs. the recommended change, with a reason and priority.

Recommendation sources:
  - Rules engine issues (low CTR, high CPM, etc.)
  - Objective-optimization mapping
  - Audience demographics insights
  - Budget analysis
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from utils.currency import get_currency_symbol

log = logging.getLogger("recommendation_engine")


# ---------------------------------------------------------------------------
# Objective / Optimization mapping (matching campaign_publisher.py)
# ---------------------------------------------------------------------------
OBJECTIVE_OPTIMIZATION_MAP = {
    "OUTCOME_TRAFFIC":       {"optimization_goal": "LINK_CLICKS",         "billing_event": "IMPRESSIONS"},
    "OUTCOME_LEADS":         {"optimization_goal": "OFFSITE_CONVERSIONS", "billing_event": "IMPRESSIONS"},
    "OUTCOME_AWARENESS":     {"optimization_goal": "REACH",               "billing_event": "IMPRESSIONS"},
    "OUTCOME_SALES":         {"optimization_goal": "OFFSITE_CONVERSIONS", "billing_event": "IMPRESSIONS"},
    "OUTCOME_ENGAGEMENT":    {"optimization_goal": "POST_ENGAGEMENT",     "billing_event": "IMPRESSIONS"},
    "OUTCOME_APP_PROMOTION": {"optimization_goal": "APP_INSTALLS",        "billing_event": "IMPRESSIONS"},
}

# ---------------------------------------------------------------------------
# Budget thresholds (in paisa/cents)
# ---------------------------------------------------------------------------
MIN_DAILY_BUDGET = 10000   # ₹100 / $1.00
LOW_BUDGET_THRESHOLD = 20000   # ₹200 / $2.00 — below this, Meta can't optimize well


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _safe_float(val, default=0.0) -> float:
    try:
        return float(str(val).replace(",", ""))
    except (ValueError, TypeError):
        return default


def _issue_keywords(issue_text: str) -> List[str]:
    """Extract normalized keywords from an issue title."""
    return issue_text.lower().split()


# ---------------------------------------------------------------------------
# Core: Generate recommendations from audit + live data
# ---------------------------------------------------------------------------

async def generate_recommendations(
    audit_report: Dict[str, Any],
    campaign_details: Dict[str, Any],
    adsets: List[Dict[str, Any]],
    ads: List[Dict[str, Any]],
    currency_code: str = "USD",
) -> Dict[str, Any]:
    """
    Generate field-level recommendations by comparing audit issues against
    current live campaign/adset/ad settings from Meta.

    Returns:
        {
            "campaign": {
                "entity_id": "...",
                "entity_name": "...",
                "current": { ... },
                "recommendations": [ { field, current_value, recommended_value, reason, priority, source } ]
            },
            "adsets": [
                {
                    "entity_id": "...",
                    "entity_name": "...",
                    "current": { ... },
                    "recommendations": [ ... ]
                }
            ],
            "ads": [
                {
                    "entity_id": "...",
                    "entity_name": "...",
                    "current": { ... },
                    "recommendations": [ ... ]
                }
            ]
        }
    """
    symbol = get_currency_symbol(currency_code)
    
    result = {
        "campaign": _analyze_campaign(audit_report, campaign_details),
        "adsets":   [_analyze_adset(audit_report, adset, campaign_details, symbol) for adset in adsets],
        "ads":      [_analyze_ad(audit_report, ad) for ad in ads],
    }

    # Count total
    total = len(result["campaign"].get("recommendations", []))
    for adset in result["adsets"]:
        total += len(adset.get("recommendations", []))
    for ad in result["ads"]:
        total += len(ad.get("recommendations", []))
    result["total_recommendations"] = total

    log.info(f"[RECOMMEND] Generated {total} recommendations for campaign {campaign_details.get('id')}")
    return result


# ---------------------------------------------------------------------------
# Campaign-level recommendations
# ---------------------------------------------------------------------------

def _analyze_campaign(
    audit: Dict[str, Any],
    campaign: Dict[str, Any],
) -> Dict[str, Any]:
    """Generate recommendations for campaign-level fields."""
    recs: List[Dict[str, Any]] = []
    campaign_id = campaign.get("id", "")
    campaign_name = campaign.get("name", "Unknown")
    objective = campaign.get("objective", "")
    status = campaign.get("status", "")

    issues = audit.get("issues", [])
    summary = audit.get("summary", {})
    health_score = summary.get("health_score", 100)

    # --- Status recommendation ---
    # If campaign has critical issues and is ACTIVE, suggest pausing
    critical_issues = [i for i in issues
                       if i.get("severity", "").lower() == "critical"
                       and (i.get("campaign", "") == campaign_name or not i.get("campaign"))]

    not_delivering = any("not delivering" in i.get("issue", "").lower() for i in critical_issues)

    if not_delivering and status == "ACTIVE":
        recs.append({
            "field": "status",
            "current_value": "ACTIVE",
            "recommended_value": "PAUSED",
            "reason": "Campaign is not delivering any impressions. Pause and review setup before restarting.",
            "priority": "HIGH",
            "source": "rules_engine",
        })

    # --- Objective-optimization alignment ---
    expected = OBJECTIVE_OPTIMIZATION_MAP.get(objective)
    if expected:
        bid_strategy = campaign.get("bid_strategy", "")
        if bid_strategy and bid_strategy not in ("LOWEST_COST_WITHOUT_CAP", "LOWEST_COST_WITH_BID_CAP", "COST_CAP"):
            recs.append({
                "field": "bid_strategy",
                "current_value": bid_strategy,
                "recommended_value": "LOWEST_COST_WITHOUT_CAP",
                "reason": "Auto-bid strategy lets Meta optimize delivery for lowest cost per result.",
                "priority": "MEDIUM",
                "source": "objective_analysis",
            })

    current = {
        "id": campaign_id,
        "name": campaign_name,
        "status": status,
        "objective": objective,
        "daily_budget": campaign.get("daily_budget"),
        "lifetime_budget": campaign.get("lifetime_budget"),
        "bid_strategy": campaign.get("bid_strategy"),
        "special_ad_categories": campaign.get("special_ad_categories", []),
    }

    return {
        "entity_id": campaign_id,
        "entity_name": campaign_name,
        "entity_type": "campaign",
        "current": current,
        "recommendations": recs,
    }


# ---------------------------------------------------------------------------
# Ad Set-level recommendations
# ---------------------------------------------------------------------------

def _analyze_adset(
    audit: Dict[str, Any],
    adset: Dict[str, Any],
    campaign: Dict[str, Any],
    symbol: str = "$",
) -> Dict[str, Any]:
    """Generate recommendations for ad set-level fields."""
    recs: List[Dict[str, Any]] = []
    adset_id = adset.get("id", "")
    adset_name = adset.get("name", "Unknown")
    objective = campaign.get("objective", "")

    # --- Skip expired ad sets (end_time in the past) ---
    end_time_str = adset.get("end_time")
    if end_time_str:
        try:
            # Meta returns format like '2026-02-07T20:00:00+0530'
            # Python 3.10 fromisoformat needs colon in tz: '+05:30'
            import re
            fixed_str = re.sub(r'([+-]\d{2})(\d{2})$', r'\1:\2', end_time_str)
            end_time = datetime.fromisoformat(fixed_str)
            if end_time.astimezone(timezone.utc) < datetime.now(timezone.utc):
                log.info(f"[RECOMMEND] Skipping expired adset {adset_id} (end_time={end_time_str})")
                return {
                    "entity_id": adset_id,
                    "entity_name": adset_name,
                    "entity_type": "adset",
                    "current": {
                        "id": adset_id,
                        "name": adset_name,
                        "status": adset.get("status"),
                        "end_time": end_time_str,
                    },
                    "recommendations": [],
                    "skipped_reason": "Ad set has expired (end_time is in the past). Cannot be edited.",
                }
        except (ValueError, TypeError):
            pass  # If parsing fails, continue with analysis

    issues = audit.get("issues", [])
    data_table = audit.get("data_table", [])
    demographics = audit.get("audience_demographics", {})

    # --- Daily budget ---
    daily_budget = _safe_float(adset.get("daily_budget", 0))

    if daily_budget > 0 and daily_budget < LOW_BUDGET_THRESHOLD:
        recs.append({
            "field": "daily_budget",
            "current_value": int(daily_budget),
            "recommended_value": LOW_BUDGET_THRESHOLD,
            "reason": f"Current budget ({symbol}{int(daily_budget/100)}) is too low for Meta to optimize delivery. "
                      f"Recommended minimum is {symbol}{int(LOW_BUDGET_THRESHOLD/100)} for meaningful results.",
            "priority": "HIGH",
            "source": "budget_analysis",
        })

    # Check for high CPM → budget may need increase
    for issue in issues:
        issue_text = issue.get("issue", "").lower()
        if "cost" in issue_text or "cpm" in issue_text or "narrow" in issue_text:
            if daily_budget > 0:
                recs.append({
                    "field": "daily_budget",
                    "current_value": int(daily_budget),
                    "recommended_value": int(daily_budget * 1.5),
                    "reason": "High cost per impression detected. Increasing budget by 50% can help Meta find cheaper audiences.",
                    "priority": "MEDIUM",
                    "source": "rules_engine",
                })
            break

    # --- Optimization goal alignment ---
    current_optgoal = adset.get("optimization_goal", "")
    expected = OBJECTIVE_OPTIMIZATION_MAP.get(objective, {})
    expected_optgoal = expected.get("optimization_goal", "")

    is_valid_engagement = (
        objective == "OUTCOME_ENGAGEMENT"
        and current_optgoal in ("THRUPLAY", "POST_ENGAGEMENT", "REACH", "VIDEO_VIEWS")
    )
    is_valid_leads = (
        objective == "OUTCOME_LEADS"
        and current_optgoal in ("LEAD_GENERATION", "OFFSITE_CONVERSIONS", "QUALITY_LEAD")
    )

    if expected_optgoal and current_optgoal and current_optgoal != expected_optgoal and not (is_valid_engagement or is_valid_leads):
        recs.append({
            "field": "optimization_goal",
            "current_value": current_optgoal,
            "recommended_value": expected_optgoal,
            "reason": f"Optimization goal '{current_optgoal}' doesn't match campaign objective '{objective}'. "
                      f"Use '{expected_optgoal}' for better performance alignment.",
            "priority": "HIGH",
            "source": "objective_analysis",
        })

    # --- Targeting: Age range from demographics ---
    targeting = adset.get("targeting", {})
    current_age_min = targeting.get("age_min", 18)
    current_age_max = targeting.get("age_max", 65)

    # Check audience demographics for better age targeting
    adset_demos = demographics.get("adset_level", [])
    best_age = _find_best_demographic_segment(adset_demos, adset_id, "age")

    if best_age:
        rec_age_min, rec_age_max = _parse_age_range(best_age)
        if rec_age_min and rec_age_max:
            if rec_age_min != current_age_min or rec_age_max != current_age_max:
                recs.append({
                    "field": "targeting.age_min",
                    "current_value": current_age_min,
                    "recommended_value": rec_age_min,
                    "reason": f"Best-performing age group is {best_age}. Focusing on this range can improve ROI.",
                    "priority": "MEDIUM",
                    "source": "audience_analysis",
                })
                recs.append({
                    "field": "targeting.age_max",
                    "current_value": current_age_max,
                    "recommended_value": rec_age_max,
                    "reason": f"Best-performing age group is {best_age}. Focusing on this range can improve ROI.",
                    "priority": "MEDIUM",
                    "source": "audience_analysis",
                })

    # --- Frequency → ad fatigue check ---
    for issue in issues:
        issue_text = issue.get("issue", "").lower()
        if "same people" in issue_text or "fatigue" in issue_text or "frequency" in issue_text:
            # If frequency is high, suggest expanding audience
            geo = targeting.get("geo_locations", {})
            countries = geo.get("countries", [])
            if len(countries) == 1:
                recs.append({
                    "field": "targeting.geo_locations",
                    "current_value": {"countries": countries},
                    "recommended_value": {"countries": countries + ["US"]},
                    "reason": "High ad frequency detected. Expanding to additional countries can help reach fresh audiences.",
                    "priority": "MEDIUM",
                    "source": "rules_engine",
                })
            break

    # --- Status recommendation for underperforming ad sets ---
    adset_status = adset.get("status", "")
    if adset_status == "ACTIVE":
        # Check if this ad set has critical issues
        for issue in issues:
            if "not delivering" in issue.get("issue", "").lower() or "no impressions" in issue.get("issue", "").lower():
                recs.append({
                    "field": "status",
                    "current_value": "ACTIVE",
                    "recommended_value": "PAUSED",
                    "reason": "This ad set has no delivery. Consider pausing and reviewing the targeting or budget.",
                    "priority": "HIGH",
                    "source": "rules_engine",
                })
                break

    current = {
        "id": adset_id,
        "name": adset_name,
        "status": adset.get("status"),
        "daily_budget": adset.get("daily_budget"),
        "lifetime_budget": adset.get("lifetime_budget"),
        "optimization_goal": adset.get("optimization_goal"),
        "billing_event": adset.get("billing_event"),
        "bid_strategy": adset.get("bid_strategy"),
        "targeting": targeting,
        "start_time": adset.get("start_time"),
        "end_time": adset.get("end_time"),
    }

    return {
        "entity_id": adset_id,
        "entity_name": adset_name,
        "entity_type": "adset",
        "current": current,
        "recommendations": recs,
    }


# ---------------------------------------------------------------------------
# Ad-level recommendations
# ---------------------------------------------------------------------------

def _analyze_ad(
    audit: Dict[str, Any],
    ad: Dict[str, Any],
) -> Dict[str, Any]:
    """Generate recommendations for ad-level fields (excluding creative changes)."""
    recs: List[Dict[str, Any]] = []
    ad_id = ad.get("id", "")
    ad_name = ad.get("name", "Unknown")
    ad_status = ad.get("status", "")

    # NOTE: We intentionally do NOT recommend creative changes here.
    # Creative changes need a more powerful model and separate flow.

    issues = audit.get("issues", [])

    # Check creative analysis for this ad's performance
    creative_analysis = audit.get("creative_analysis", {})
    creative_list = creative_analysis.get("creatives", [])

    # If ad has very low quality score (from creative analysis), suggest pausing
    for creative in creative_list:
        if str(creative.get("ad_id", "")) == str(ad_id):
            quality_score = creative.get("quality_score", 100)
            if quality_score < 40 and ad_status == "ACTIVE":
                recs.append({
                    "field": "status",
                    "current_value": "ACTIVE",
                    "recommended_value": "PAUSED",
                    "reason": f"Creative quality score is very low ({quality_score}/100). "
                              f"Pause this ad and create a new one with better visuals.",
                    "priority": "HIGH",
                    "source": "creative_analysis",
                })
            break

    current = {
        "id": ad_id,
        "name": ad_name,
        "status": ad_status,
        "adset_id": ad.get("adset_id"),
        "creative": ad.get("creative", {}),
    }

    return {
        "entity_id": ad_id,
        "entity_name": ad_name,
        "entity_type": "ad",
        "current": current,
        "recommendations": recs,
    }


# ---------------------------------------------------------------------------
# Demographic analysis helpers
# ---------------------------------------------------------------------------

def _find_best_demographic_segment(
    demo_list: List[Dict[str, Any]],
    entity_id: str,
    dimension: str,
) -> Optional[str]:
    """
    From demographic data, find the best-performing segment for a given entity.
    Returns the segment value (e.g., '25-34') or None.
    """
    for entry in demo_list:
        if str(entry.get("adset_id", "")) != str(entity_id):
            continue

        segments = entry.get("demographics", {}).get(dimension, [])
        if not segments:
            continue

        # Find segment with highest impressions
        best = max(segments, key=lambda s: _safe_float(s.get("impressions", 0)), default=None)
        if best:
            return best.get("value", best.get(dimension, ""))

    return None


def _parse_age_range(age_str: str):
    """
    Parse an age range string like '25-34' into (min, max).
    Returns (None, None) if parsing fails.
    """
    try:
        if "-" in str(age_str):
            parts = str(age_str).split("-")
            return int(parts[0].strip()), int(parts[1].strip().replace("+", ""))
        elif "+" in str(age_str):
            return int(str(age_str).replace("+", "").strip()), 65
    except (ValueError, IndexError):
        pass
    return None, None
