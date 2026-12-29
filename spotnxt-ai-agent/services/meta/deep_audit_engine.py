# services/meta/deep_audit_engine.py
"""
Deep Audit Engine — Granular Per-Entity Diagnosis

Analyzes every campaign, ad set, and ad individually to find exact
reasons why ads aren't working (no clicks, high cost, poor delivery, etc.)
and generates auto-fix payloads that can be applied via the Meta API.

Output: A structured diagnosis per entity with root cause chains and
ready-to-apply fix payloads.
"""

import logging
from typing import Any, Dict, List, Optional
from datetime import datetime, timezone

from utils.currency import get_currency_symbol

log = logging.getLogger("deep_audit_engine")


# ---------------------------------------------------------------------------
# Benchmarks per objective (industry averages)
# ---------------------------------------------------------------------------
BENCHMARKS = {
    "OUTCOME_TRAFFIC":       {"ctr": 0.90, "cpc": 1.50, "cpm": 12.0, "frequency": 3.0},
    "OUTCOME_LEADS":         {"ctr": 0.80, "cpc": 2.00, "cpm": 15.0, "frequency": 3.0},
    "OUTCOME_SALES":         {"ctr": 0.70, "cpc": 2.50, "cpm": 18.0, "frequency": 2.5},
    "OUTCOME_AWARENESS":     {"ctr": 0.50, "cpc": 3.00, "cpm": 8.0,  "frequency": 4.0},
    "OUTCOME_ENGAGEMENT":    {"ctr": 1.00, "cpc": 1.00, "cpm": 10.0, "frequency": 3.5},
    "OUTCOME_APP_PROMOTION": {"ctr": 0.80, "cpc": 2.00, "cpm": 14.0, "frequency": 3.0},
}
DEFAULT_BENCH = {"ctr": 0.80, "cpc": 2.00, "cpm": 12.0, "frequency": 3.0}

OBJECTIVE_OPT_MAP = {
    "OUTCOME_TRAFFIC":       {"optimization_goal": "LINK_CLICKS",         "billing_event": "IMPRESSIONS"},
    "OUTCOME_LEADS":         {"optimization_goal": "OFFSITE_CONVERSIONS", "billing_event": "IMPRESSIONS"},
    "OUTCOME_AWARENESS":     {"optimization_goal": "REACH",               "billing_event": "IMPRESSIONS"},
    "OUTCOME_SALES":         {"optimization_goal": "OFFSITE_CONVERSIONS", "billing_event": "IMPRESSIONS"},
    "OUTCOME_ENGAGEMENT":    {"optimization_goal": "POST_ENGAGEMENT",     "billing_event": "IMPRESSIONS"},
    "OUTCOME_APP_PROMOTION": {"optimization_goal": "APP_INSTALLS",        "billing_event": "IMPRESSIONS"},
}

MIN_BUDGET_PAISA = 10000   # ₹100 / $1
LOW_BUDGET_PAISA = 20000   # ₹200 / $2


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _sf(val, default=0.0) -> float:
    try:
        return float(str(val).replace(",", ""))
    except (ValueError, TypeError):
        return default


def _agg_summaries(summaries: list) -> Dict[str, float]:
    """Aggregate daily summaries into totals."""
    spend = sum(_sf(s.get("spend")) for s in summaries)
    imps = sum(int(_sf(s.get("impressions"))) for s in summaries)
    clicks = sum(int(_sf(s.get("clicks"))) for s in summaries)
    results = sum(_sf(s.get("conversions") or s.get("results") or 0) for s in summaries)
    freqs = [_sf(s.get("frequency")) for s in summaries if s.get("frequency")]
    freq = sum(freqs) / len(freqs) if freqs else 0.0

    ctr = (clicks / imps * 100) if imps > 0 else 0.0
    cpc = (spend / clicks) if clicks > 0 else 0.0
    cpm = (spend / imps * 1000) if imps > 0 else 0.0
    cpa = (spend / results) if results > 0 else 0.0

    return {
        "spend": spend, "impressions": imps, "clicks": clicks,
        "conversions": results, "ctr": round(ctr, 2), "cpc": round(cpc, 2),
        "cpm": round(cpm, 2), "cpa": round(cpa, 2), "frequency": round(freq, 2),
    }


# ---------------------------------------------------------------------------
# Issue builders
# ---------------------------------------------------------------------------
def _issue(issue_id: str, title: str, severity: str, evidence: str,
           root_cause: str, chain: list, fix_type: str, fix_desc: str,
           fix_payload: dict = None) -> dict:
    return {
        "issue_id": issue_id,
        "title": title,
        "severity": severity,
        "evidence": evidence,
        "root_cause": root_cause,
        "root_cause_chain": chain,
        "auto_fix": {
            "fix_type": fix_type,
            "description": fix_desc,
            "payload": fix_payload or {},
        },
    }


# ---------------------------------------------------------------------------
# 1. Campaign-level diagnosis
# ---------------------------------------------------------------------------
def diagnose_campaign(
    campaign: Dict[str, Any],
    objective: str = "",
    currency_symbol: str = "$",
) -> Dict[str, Any]:
    """Full diagnosis for a single campaign."""
    c_id = str(campaign.get("id", ""))
    c_name = campaign.get("name", "Unknown")
    c_status = campaign.get("status", "")
    obj = objective or campaign.get("objective", "")
    bench = BENCHMARKS.get(obj, DEFAULT_BENCH)

    issues: List[dict] = []

    # Aggregate metrics from ad sets
    all_summaries = []
    for adset in campaign.get("ad_sets", []):
        all_summaries.extend(adset.get("daily_summaries", []))
    if not all_summaries:
        all_summaries = campaign.get("daily_summaries", [])

    m = _agg_summaries(all_summaries)

    # --- 1. Not delivering ---
    if m["spend"] == 0 and m["impressions"] == 0:
        issues.append(_issue(
            "campaign_not_delivering", "Campaign Not Delivering — Zero Impressions",
            "critical",
            "Spend is ₹0 and impressions are 0. Campaign hasn't started.",
            "Campaign setup issue — may be paused, awaiting review, or payment failure",
            ["no_delivery", "setup_incomplete"],
            "status_change",
            "Check campaign is ACTIVE, budget is set, payment method is valid",
            {"status": "ACTIVE"} if c_status == "PAUSED" else {},
        ))

    # --- 2. Bid strategy misalignment ---
    bid = campaign.get("bid_strategy", "")
    if bid and bid not in ("LOWEST_COST_WITHOUT_CAP", "LOWEST_COST_WITH_BID_CAP", "COST_CAP"):
        issues.append(_issue(
            "campaign_bid_strategy", "Bid Strategy May Limit Delivery",
            "warning",
            f"Current bid strategy: {bid}",
            "Non-standard bid strategy can restrict Meta's optimization",
            ["bid_strategy_mismatch"],
            "campaign_update",
            "Switch to LOWEST_COST_WITHOUT_CAP for maximum delivery",
            {"bid_strategy": "LOWEST_COST_WITHOUT_CAP"},
        ))

    # --- 3. Low overall CTR ---
    if m["impressions"] > 500 and m["ctr"] < bench["ctr"] * 0.5:
        issues.append(_issue(
            "campaign_low_ctr",
            f"Campaign CTR Very Low ({m['ctr']}% vs {bench['ctr']}% benchmark)",
            "critical",
            f"CTR is {m['ctr']}% across {m['impressions']} impressions",
            "Ads aren't compelling enough — creative or targeting issue",
            ["weak_creative", "audience_mismatch"],
            "requires_adset_ad_diagnosis",
            "Deep-dive into individual ads to find the weakest performers",
        ))

    # --- 4. High frequency ---
    if m["frequency"] > bench["frequency"]:
        issues.append(_issue(
            "campaign_high_frequency",
            f"Ad Fatigue — Frequency at {m['frequency']}x",
            "warning",
            f"Average frequency is {m['frequency']} (limit: {bench['frequency']})",
            "Same audience seeing ads too often",
            ["audience_saturation", "creative_fatigue"],
            "targeting_update",
            "Expand audience or create new ad variations",
        ))

    status_label = "CRITICAL" if any(i["severity"] == "critical" for i in issues) else \
                   "WARNING" if issues else "HEALTHY"

    return {
        "entity_id": c_id,
        "entity_type": "campaign",
        "entity_name": c_name,
        "status": status_label,
        "entity_status": c_status,
        "objective": obj,
        "metrics": m,
        "issues": issues,
    }


# ---------------------------------------------------------------------------
# 2. AdSet-level diagnosis
# ---------------------------------------------------------------------------
def diagnose_adset(
    adset: Dict[str, Any],
    campaign_objective: str = "",
    currency_symbol: str = "$",
) -> Dict[str, Any]:
    """Full diagnosis for a single ad set."""
    s_id = str(adset.get("id", ""))
    s_name = adset.get("name", "Unknown")
    s_status = adset.get("status", "")
    bench = BENCHMARKS.get(campaign_objective, DEFAULT_BENCH)

    issues: List[dict] = []
    summaries = adset.get("daily_summaries", [])
    m = _agg_summaries(summaries)

    # --- 1. Not delivering ---
    if m["spend"] == 0 and m["impressions"] == 0 and s_status == "ACTIVE":
        issues.append(_issue(
            "adset_not_delivering", "Ad Set Not Delivering",
            "critical",
            "Zero spend and zero impressions on an ACTIVE ad set",
            "Targeting too narrow, budget too low, or scheduling issue",
            ["no_delivery", "targeting_too_narrow", "budget_insufficient"],
            "adset_update",
            "Check targeting breadth and ensure daily budget >= ₹200",
        ))

    # --- 2. Budget too low ---
    daily_budget = _sf(adset.get("daily_budget", 0))
    if 0 < daily_budget < LOW_BUDGET_PAISA:
        issues.append(_issue(
            "adset_low_budget",
            f"Budget Too Low ({currency_symbol}{int(daily_budget / 100)})",
            "warning",
            f"Daily budget is {currency_symbol}{int(daily_budget / 100)} — Meta needs at least {currency_symbol}{int(LOW_BUDGET_PAISA / 100)} to optimize",
            "Insufficient budget prevents the algorithm from learning",
            ["budget_insufficient", "learning_limited"],
            "adset_update",
            f"Increase daily budget to at least {currency_symbol}{int(LOW_BUDGET_PAISA / 100)}",
            {"daily_budget": str(LOW_BUDGET_PAISA)},
        ))

    # --- 3. Optimization goal mismatch ---
    expected = OBJECTIVE_OPT_MAP.get(campaign_objective, {})
    current_opt = adset.get("optimization_goal", "")
    expected_opt = expected.get("optimization_goal", "")
    
    is_valid_engagement = (
        campaign_objective == "OUTCOME_ENGAGEMENT"
        and current_opt in ("THRUPLAY", "POST_ENGAGEMENT", "REACH", "VIDEO_VIEWS")
    )
    is_valid_leads = (
        campaign_objective == "OUTCOME_LEADS"
        and current_opt in ("LEAD_GENERATION", "OFFSITE_CONVERSIONS", "QUALITY_LEAD")
    )

    if expected_opt and current_opt and current_opt != expected_opt and not (is_valid_engagement or is_valid_leads):
        issues.append(_issue(
            "adset_opt_mismatch",
            f"Optimization Goal Mismatch: '{current_opt}' vs expected '{expected_opt}'",
            "critical",
            f"Ad set uses '{current_opt}' but campaign objective '{campaign_objective}' works best with '{expected_opt}'",
            "Misaligned optimization prevents Meta from finding the right audience",
            ["optimization_mismatch", "objective_misalignment"],
            "adset_update",
            f"Change optimization goal to '{expected_opt}'",
            {"optimization_goal": expected_opt},
        ))

    # --- 4. High CPM ---
    if m["impressions"] > 200 and m["cpm"] > bench["cpm"] * 2:
        targeting = adset.get("targeting", {})
        issues.append(_issue(
            "adset_high_cpm",
            f"High Cost Per Impression ({currency_symbol}{m['cpm']} CPM)",
            "warning",
            f"CPM is {currency_symbol}{m['cpm']} — {round(m['cpm'] / bench['cpm'], 1)}x above benchmark",
            "Audience too narrow or highly competitive segment",
            ["audience_too_narrow", "high_competition"],
            "adset_update",
            "Broaden age range or expand geo targeting",
            _build_targeting_expansion_fix(targeting),
        ))

    # --- 5. Low CTR at adset level ---
    if m["impressions"] > 500 and m["ctr"] < bench["ctr"] * 0.5:
        issues.append(_issue(
            "adset_low_ctr",
            f"Low Click Rate ({m['ctr']}%) — Ads Not Engaging",
            "critical",
            f"CTR is {m['ctr']}% across {m['impressions']} impressions (benchmark: {bench['ctr']}%)",
            "Creatives within this ad set aren't compelling",
            ["weak_creatives", "audience_creative_mismatch"],
            "requires_ad_diagnosis",
            "Check individual ad performance within this ad set",
        ))

    # --- 6. High frequency ---
    if m["frequency"] > bench["frequency"]:
        issues.append(_issue(
            "adset_high_frequency",
            f"Same People Seeing Ads {m['frequency']}x",
            "warning",
            f"Frequency is {m['frequency']} (limit: {bench['frequency']})",
            "Audience is saturated — same people seeing ads repeatedly",
            ["audience_exhaustion", "creative_fatigue"],
            "adset_update",
            "Expand audience size or refresh creatives",
        ))

    status_label = "CRITICAL" if any(i["severity"] == "critical" for i in issues) else \
                   "WARNING" if issues else "HEALTHY"

    return {
        "entity_id": s_id,
        "entity_type": "adset",
        "entity_name": s_name,
        "status": status_label,
        "entity_status": s_status,
        "metrics": m,
        "issues": issues,
    }


# ---------------------------------------------------------------------------
# 3. Ad-level diagnosis
# ---------------------------------------------------------------------------
def diagnose_ad(
    ad: Dict[str, Any],
    campaign_objective: str = "",
    currency_symbol: str = "$",
) -> Dict[str, Any]:
    """Full diagnosis for a single ad."""
    a_id = str(ad.get("id", ""))
    a_name = ad.get("name", "Unknown")
    a_status = ad.get("status", "")
    bench = BENCHMARKS.get(campaign_objective, DEFAULT_BENCH)

    issues: List[dict] = []
    summaries = ad.get("daily_summaries", [])
    m = _agg_summaries(summaries)

    # --- 1. Not delivered ---
    if m["impressions"] == 0 and a_status == "ACTIVE":
        issues.append(_issue(
            "ad_not_delivered", "Ad Has Zero Impressions",
            "critical",
            "This ad hasn't been shown to anyone yet",
            "Ad may be pending review, disapproved, or out-competed by other ads in the ad set",
            ["pending_review", "ad_disapproved", "internal_competition"],
            "ad_status_check",
            "Check if ad is approved in Meta Ads Manager. If disapproved, fix the creative.",
        ))

    # --- 2. Impressions but zero clicks ---
    if m["impressions"] > 100 and m["clicks"] == 0:
        issues.append(_issue(
            "ad_zero_clicks",
            f"Zero Clicks from {m['impressions']} Impressions — Complete Creative Failure",
            "critical",
            f"Shown {m['impressions']} times, 0 clicks. The ad is invisible to the audience.",
            "Creative doesn't stop the scroll — no hook, weak visual, or wrong audience",
            ["no_scroll_stop", "weak_hook", "creative_invisible"],
            "creative_swap",
            "Replace headline and image with benefit-focused content. Use a real photo or bold question.",
            {"status": "PAUSED"},  # Pause this ad and create new creative
        ))

    # --- 3. Very low CTR ---
    if m["impressions"] > 200 and 0 < m["ctr"] < bench["ctr"] * 0.3:
        issues.append(_issue(
            "ad_very_low_ctr",
            f"Ad CTR Critically Low at {m['ctr']}%",
            "critical",
            f"Only {m['clicks']} clicks from {m['impressions']} impressions ({m['ctr']}% CTR)",
            "Creative isn't compelling — doesn't stand out in the feed",
            ["weak_visual", "generic_headline", "no_benefit_hook"],
            "creative_swap",
            "Create new version with: bold headline, real photo, clear benefit in first 3 seconds",
            {"status": "PAUSED"},
        ))

    # --- 4. Below-average CTR ---
    elif m["impressions"] > 500 and m["ctr"] < bench["ctr"]:
        issues.append(_issue(
            "ad_below_avg_ctr",
            f"Ad CTR Below Average ({m['ctr']}% vs {bench['ctr']}% benchmark)",
            "warning",
            f"CTR of {m['ctr']}% is below the {bench['ctr']}% benchmark for this objective",
            "Ad gets some attention but isn't compelling enough to drive clicks",
            ["needs_stronger_hook", "copy_improvement_needed"],
            "creative_swap",
            "Test 2-3 headline variations. Try a question or surprising stat.",
            {"status": "PAUSED"},
        ))

    # --- 5. High CPC ---
    if m["clicks"] > 10 and m["cpc"] > bench["cpc"] * 2:
        issues.append(_issue(
            "ad_high_cpc",
            f"Each Click Costs {currency_symbol}{m['cpc']:.2f} — Too Expensive",
            "warning",
            f"CPC is {currency_symbol}{m['cpc']:.2f} (benchmark: {currency_symbol}{bench['cpc']:.2f})",
            "Low relevance score or targeting too competitive",
            ["low_relevance", "expensive_audience"],
            "targeting_and_creative",
            "Improve ad relevance or shift to broader audience",
        ))

    # --- 6. Spending but no conversions ---
    if m["spend"] > 0 and m["clicks"] > 50 and m["conversions"] == 0:
        issues.append(_issue(
            "ad_no_conversions",
            f"Spent {currency_symbol}{m['spend']:.2f} with {m['clicks']} Clicks, Zero Conversions",
            "critical",
            f"{m['clicks']} people clicked but none converted — landing page disconnect",
            "Ad promise doesn't match landing page experience",
            ["landing_page_mismatch", "slow_page", "unclear_cta"],
            "landing_page_audit",
            "Ensure landing page headline matches ad, loads < 3s on mobile, has clear CTA above fold. Pausing ad.",
            {"status": "PAUSED"},
        ))

    status_label = "CRITICAL" if any(i["severity"] == "critical" for i in issues) else \
                   "WARNING" if issues else "HEALTHY"

    return {
        "entity_id": a_id,
        "entity_type": "ad",
        "entity_name": a_name,
        "status": status_label,
        "entity_status": a_status,
        "metrics": m,
        "issues": issues,
    }


# ---------------------------------------------------------------------------
# 4. Targeting expansion helper
# ---------------------------------------------------------------------------
def _build_targeting_expansion_fix(targeting: dict) -> dict:
    """Build a targeting update that broadens the audience."""
    fix = {}
    age_min = targeting.get("age_min", 18)
    age_max = targeting.get("age_max", 65)

    if age_min > 18:
        fix["age_min"] = max(18, age_min - 5)
    if age_max < 65:
        fix["age_max"] = min(65, age_max + 10)

    return fix


# ---------------------------------------------------------------------------
# 5. Full deep audit orchestrator
# ---------------------------------------------------------------------------
def run_deep_diagnosis(
    campaigns: List[Dict[str, Any]],
    objective_analysis: List[Dict[str, Any]] = None,
    currency_code: str = "USD",
) -> Dict[str, Any]:
    """
    Run the complete deep audit on all campaigns, adsets, and ads.

    Returns:
    {
        "campaign_diagnoses": [...],
        "adset_diagnoses": [...],
        "ad_diagnoses": [...],
        "summary": {
            "total_entities": int,
            "critical_count": int,
            "warning_count": int,
            "healthy_count": int,
            "worst_performer": {...},
            "auto_fix_count": int,
        },
        "auto_fixes": [...]  # All actionable fixes
    }
    """
    obj_analysis = objective_analysis or []
    symbol = get_currency_symbol(currency_code)

    campaign_diags = []
    adset_diags = []
    ad_diags = []
    all_fixes = []

    for campaign in campaigns:
        c_id = str(campaign.get("id", ""))
        obj_data = next((o for o in obj_analysis if str(o.get("campaign_id")) == c_id), None)
        obj = campaign.get("objective", "")
        if obj_data:
            # Map AWARENESS/CONSIDERATION/CONVERSION back to Meta objective
            obj = obj or obj_data.get("meta_objective", "")

        # Campaign diagnosis
        c_diag = diagnose_campaign(campaign, obj, symbol)
        campaign_diags.append(c_diag)

        # AdSet diagnoses
        for adset in campaign.get("ad_sets", []):
            s_diag = diagnose_adset(adset, obj, symbol)
            s_diag["campaign_id"] = c_id
            s_diag["campaign_name"] = campaign.get("name", "")
            adset_diags.append(s_diag)

            # Ad diagnoses
            for ad in adset.get("ads", []):
                a_diag = diagnose_ad(ad, obj, symbol)
                a_diag["campaign_id"] = c_id
                a_diag["adset_id"] = str(adset.get("id", ""))
                a_diag["adset_name"] = adset.get("name", "")
                ad_diags.append(a_diag)

    # Collect all auto-fixes
    for diag_list in [campaign_diags, adset_diags, ad_diags]:
        for diag in diag_list:
            for issue in diag.get("issues", []):
                fix = issue.get("auto_fix", {})
                if fix.get("fix_type"):
                    all_fixes.append({
                        "entity_type": diag["entity_type"],
                        "entity_id": diag["entity_id"],
                        "entity_name": diag["entity_name"],
                        "fix_type": fix["fix_type"],
                        "description": fix["description"],
                        "payload": fix.get("payload", {}),
                        "issue_title": issue["title"],
                        "severity": issue["severity"],
                        "evidence": issue.get("evidence", ""),
                        "root_cause": issue.get("root_cause", ""),
                    })

    # Summary stats
    all_diags = campaign_diags + adset_diags + ad_diags
    critical_count = sum(1 for d in all_diags if d["status"] == "CRITICAL")
    warning_count = sum(1 for d in all_diags if d["status"] == "WARNING")
    healthy_count = sum(1 for d in all_diags if d["status"] == "HEALTHY")

    # Find worst performer
    worst = None
    for d in all_diags:
        if d["status"] == "CRITICAL":
            if worst is None or len(d.get("issues", [])) > len(worst.get("issues", [])):
                worst = d

    return {
        "campaign_diagnoses": campaign_diags,
        "adset_diagnoses": adset_diags,
        "ad_diagnoses": ad_diags,
        "summary": {
            "total_entities": len(all_diags),
            "critical_count": critical_count,
            "warning_count": warning_count,
            "healthy_count": healthy_count,
            "worst_performer": {
                "entity_type": worst["entity_type"],
                "entity_name": worst["entity_name"],
                "issue_count": len(worst.get("issues", [])),
            } if worst else None,
            "auto_fix_count": len(all_fixes),
        },
        "auto_fixes": all_fixes,
    }
