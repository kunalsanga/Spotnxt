# agents/tools/analysis/general_analysis/structural_audit.py
"""
AUDIT REWORK v2 — Structural Audit Node

Analyses campaign STRUCTURE for common setup mistakes that no amount
of metric analysis can catch.  These are the issues an experienced
media buyer spots in 30 seconds by opening Ads Manager.
"""

import logging
from typing import Dict, Any, List
from datetime import datetime, timezone
from langchain_core.runnables import RunnableConfig
from agents.state import AgentState
from agents.utils import get_task_logger

try:
    from utils.audit_logger import get_audit_logger
except ImportError:
    def get_audit_logger(): return None

logger = logging.getLogger(__name__)


# =========================================================
# STRUCTURAL CHECK FUNCTIONS
# =========================================================

def _check_objective_optimization_mismatch(
    campaign_obj: str,
    adset_opt_goal: str,
    adset_name: str,
    campaign_name: str,
) -> dict | None:
    """Check if optimization_goal aligns with campaign objective."""
    obj = (campaign_obj or "").upper()
    opt = (adset_opt_goal or "").upper()

    # Known mismatches
    mismatches = []
    if "LEAD" in obj or "OUTCOME_LEADS" in obj:
        if opt in ("LINK_CLICKS", "IMPRESSIONS", "REACH", "LANDING_PAGE_VIEWS"):
            mismatches.append(
                f"Campaign objective is Leads but ad set '{adset_name}' "
                f"optimizes for {opt} — Meta will find clickers, not form-fillers"
            )
    elif "SALES" in obj or "CONVERSION" in obj or "OUTCOME_SALES" in obj:
        if opt in ("LINK_CLICKS", "IMPRESSIONS", "REACH", "LANDING_PAGE_VIEWS"):
            mismatches.append(
                f"Campaign objective is Sales/Conversions but ad set '{adset_name}' "
                f"optimizes for {opt} — Meta won't optimize for purchases"
            )
    elif "TRAFFIC" in obj or "OUTCOME_TRAFFIC" in obj:
        if opt in ("IMPRESSIONS", "REACH"):
            mismatches.append(
                f"Campaign objective is Traffic but ad set '{adset_name}' "
                f"optimizes for {opt} — clicks won't be maximized"
            )

    if mismatches:
        return {
            "check": "Objective-Optimization Mismatch",
            "severity": "critical",
            "campaign": campaign_name,
            "adset": adset_name,
            "detail": mismatches[0],
            "fix": (
                f"Change the ad set optimization goal to match the campaign objective. "
                f"For '{obj}' campaigns, use the corresponding optimization goal "
                f"(e.g., LEAD_GENERATION for Leads, OFFSITE_CONVERSIONS for Sales)."
            ),
        }
    return None


def _check_missing_pixel(
    campaign_obj: str,
    promoted_obj: dict,
    adset_name: str,
    campaign_name: str,
) -> dict | None:
    """Conversion campaigns must have a pixel configured."""
    obj = (campaign_obj or "").upper()
    needs_pixel = any(k in obj for k in ["CONVERSION", "SALES", "OUTCOME_SALES", "LEAD", "OUTCOME_LEADS"])

    if needs_pixel and promoted_obj.get("type") not in ("pixel", "page"):
        return {
            "check": "Missing Pixel / Conversion Tracking",
            "severity": "critical",
            "campaign": campaign_name,
            "adset": adset_name,
            "detail": (
                f"Campaign objective requires conversion tracking but ad set "
                f"'{adset_name}' has no pixel or page configured in promoted_object"
            ),
            "fix": "Add a Meta Pixel with the correct conversion event to the ad set's promoted_object.",
        }
    return None


def _check_audience_issues(
    targeting: dict,
    adset_name: str,
    campaign_name: str,
    campaign_obj: str,
) -> List[dict]:
    """Check for audience targeting problems."""
    issues = []
    assessment = targeting.get("audience_assessment", "balanced")

    if assessment in ("narrow", "very_narrow"):
        issues.append({
            "check": "Audience Too Narrow",
            "severity": "warning",
            "campaign": campaign_name,
            "adset": adset_name,
            "detail": (
                f"Ad set '{adset_name}' has very restricted targeting: "
                f"{targeting.get('summary', 'N/A')}. "
                f"Narrow audiences increase CPM and limit Meta's optimization."
            ),
            "fix": (
                "Expand targeting: add 5-7 more related interests, "
                "widen age range by 5-10 years, or add more cities/regions."
            ),
        })

    if assessment == "broad":
        obj = (campaign_obj or "").upper()
        if any(k in obj for k in ["CONVERSION", "SALES", "LEAD"]):
            issues.append({
                "check": "Audience Too Broad for Conversion Objective",
                "severity": "warning",
                "campaign": campaign_name,
                "adset": adset_name,
                "detail": (
                    f"Ad set '{adset_name}' has no interest targeting, no custom audiences, "
                    f"and targets all ages/genders. For conversion campaigns, this wastes budget "
                    f"on users unlikely to convert."
                ),
                "fix": (
                    "Add interest-based targeting relevant to your product, "
                    "or use Lookalike audiences based on your existing customers."
                ),
            })

    # Check for missing retargeting in conversion campaigns
    obj = (campaign_obj or "").upper()
    is_conversion = any(k in obj for k in ["CONVERSION", "SALES", "OUTCOME_SALES"])
    if is_conversion and not targeting.get("has_custom_audience") and not targeting.get("has_lookalike"):
        issues.append({
            "check": "No Retargeting or Lookalike Audiences",
            "severity": "warning",
            "campaign": campaign_name,
            "adset": adset_name,
            "detail": (
                f"Conversion campaign has no Custom Audiences or Lookalike audiences. "
                f"Cold-only targeting for conversion objectives is inefficient."
            ),
            "fix": (
                "Create a Lookalike audience from your best customers, or add a "
                "retargeting audience (website visitors, past purchasers, engaged users)."
            ),
        })

    return issues


def _check_budget_fragmentation(
    campaign_config: dict,
    currency_offset: int = 100,
) -> dict | None:
    """Check if budget is spread too thin across too many ad sets."""
    adsets = campaign_config.get("ad_sets", [])
    active_adsets = [a for a in adsets if a.get("effective_status", "").upper() == "ACTIVE"]

    if len(active_adsets) <= 1:
        return None

    # Check per-adset daily budget
    low_budget_count = 0
    for adset in active_adsets:
        daily = adset.get("daily_budget", 0)
        # Meta stores budget in smallest currency unit (cents/paise)
        daily_main = daily / currency_offset if daily > 0 else 0
        if 0 < daily_main < 5:  # Less than $5 / ₹400 equivalent
            low_budget_count += 1

    if low_budget_count >= 2:
        return {
            "check": "Budget Fragmentation",
            "severity": "warning",
            "campaign": campaign_config.get("campaign_name", "Unknown"),
            "adset": f"{low_budget_count} ad sets",
            "detail": (
                f"{low_budget_count} of {len(active_adsets)} active ad sets have very low "
                f"daily budgets. Meta needs ~50 conversions/week per ad set to exit learning phase. "
                f"Fragmented budgets prevent this."
            ),
            "fix": (
                "Consolidate budget into 1-2 best-performing ad sets. "
                "Pause the underperformers and redirect their budget."
            ),
        }
    return None


def _check_learning_phase(adset_config: dict, campaign_name: str) -> dict | None:
    """Check if ad set is stuck in learning phase."""
    learning = adset_config.get("learning_stage", "").upper()
    if learning == "LEARNING_LIMITED":
        return {
            "check": "Stuck in Learning Phase",
            "severity": "warning",
            "campaign": campaign_name,
            "adset": adset_config.get("adset_name", "Unknown"),
            "detail": (
                f"Ad set '{adset_config.get('adset_name')}' is stuck in LEARNING_LIMITED. "
                f"Meta cannot optimize delivery because the ad set isn't getting enough "
                f"conversion events (~50/week required)."
            ),
            "fix": (
                "Increase budget, broaden audience, or switch to a higher-funnel optimization "
                "event (e.g., Landing Page Views instead of Purchases) to get more signal."
            ),
        }
    return None


def _check_delivery_issues(adset_config: dict, campaign_name: str) -> dict | None:
    """Check effective_status for delivery blockers."""
    eff_status = (adset_config.get("effective_status", "") or "").upper()

    blocked_statuses = {
        "DISAPPROVED": "Ad set was disapproved by Meta's review — check ad policy compliance.",
        "PENDING_REVIEW": "Ad set is pending Meta's review — this can take up to 24 hours.",
        "CAMPAIGN_PAUSED": "Parent campaign is paused — activate the campaign first.",
        "ADSET_PAUSED": "Ad set is paused — activate it to start delivery.",
        "WITH_ISSUES": "Meta detected issues with this ad set — check issues_info for details.",
    }

    if eff_status in blocked_statuses:
        return {
            "check": f"Delivery Blocked: {eff_status}",
            "severity": "critical" if eff_status == "DISAPPROVED" else "warning",
            "campaign": campaign_name,
            "adset": adset_config.get("adset_name", "Unknown"),
            "detail": blocked_statuses[eff_status],
            "fix": (
                "Check Meta Ads Manager for the specific reason and resolve it. "
                "For disapprovals, review Meta's Advertising Standards."
            ),
        }
    return None


def _check_schedule_issues(
    adset_config: dict,
    campaign_config: dict,
) -> dict | None:
    """Check for scheduling problems."""
    campaign_name = campaign_config.get("campaign_name", "Unknown")
    adset_name = adset_config.get("adset_name", "Unknown")

    # Check if end_time has passed
    end_time = adset_config.get("end_time") or campaign_config.get("stop_time")
    if end_time:
        try:
            end_dt = datetime.fromisoformat(end_time.replace("Z", "+00:00").split("+")[0])
            if end_dt < datetime.utcnow():
                return {
                    "check": "Schedule Expired",
                    "severity": "critical",
                    "campaign": campaign_name,
                    "adset": adset_name,
                    "detail": f"Ad set end date ({end_time[:10]}) has already passed. No ads are delivering.",
                    "fix": "Remove the end date or set a new future end date.",
                }
        except Exception:
            pass

    return None


def _check_audience_overlap(configs: List[dict]) -> List[dict]:
    """Check for overlapping audiences across ad sets within the same campaign."""
    issues = []

    for campaign_config in configs:
        adsets = campaign_config.get("ad_sets", [])
        if len(adsets) <= 1:
            continue

        campaign_name = campaign_config.get("campaign_name", "Unknown")

        # Compare interest sets pairwise
        for i in range(len(adsets)):
            for j in range(i + 1, len(adsets)):
                a = adsets[i]
                b = adsets[j]
                a_interests = set(a.get("targeting", {}).get("interests", []))
                b_interests = set(b.get("targeting", {}).get("interests", []))

                if not a_interests or not b_interests:
                    continue

                overlap = a_interests & b_interests
                if len(overlap) > 0 and len(overlap) >= len(a_interests) * 0.5:
                    issues.append({
                        "check": "Audience Overlap Between Ad Sets",
                        "severity": "warning",
                        "campaign": campaign_name,
                        "adset": f"'{a.get('adset_name')}' vs '{b.get('adset_name')}'",
                        "detail": (
                            f"These ad sets share {len(overlap)} interests: "
                            f"{', '.join(list(overlap)[:5])}. "
                            f"They'll compete against each other in auction, raising costs."
                        ),
                        "fix": (
                            "Use audience exclusions to separate them, or consolidate "
                            "into a single ad set with multiple ads."
                        ),
                    })

    return issues


# =========================================================
# MAIN NODE
# =========================================================

async def structural_audit_node(
    state: AgentState,
    config: RunnableConfig,
) -> Dict[str, Any]:
    """
    Analyses campaign structure for common setup mistakes:
    - Objective-optimization mismatches
    - Missing pixels
    - Audience issues (too narrow/broad, no retargeting)
    - Budget fragmentation
    - Learning phase stuck
    - Delivery blockers (disapproved, pending, paused)
    - Schedule expiry
    - Audience overlap between ad sets
    """
    audit_logger = get_audit_logger()
    status_logger = get_task_logger(config)
    await status_logger.start_step("Running Structural Audit")

    logger.info("--- 🏗️ [STRUCTURAL] Starting Structural Audit ---")

    configurations = state.get("campaign_configurations", [])

    if audit_logger:
        audit_logger.log_node_start(
            node_name="structural_audit",
            file_name="structural_audit.py",
            input_data={"campaigns_count": len(configurations)}
        )

    all_issues: List[dict] = []

    for camp_config in configurations:
        campaign_name = camp_config.get("campaign_name", "Unknown")
        campaign_obj = camp_config.get("objective", "UNKNOWN")

        # Campaign-level checks
        budget_issue = _check_budget_fragmentation(camp_config)
        if budget_issue:
            all_issues.append(budget_issue)

        for adset_config in camp_config.get("ad_sets", []):
            adset_name = adset_config.get("adset_name", "Unknown")
            targeting = adset_config.get("targeting", {})
            promoted_obj = adset_config.get("promoted_object", {})

            # 1. Objective-Optimization Mismatch
            issue = _check_objective_optimization_mismatch(
                campaign_obj,
                adset_config.get("optimization_goal"),
                adset_name,
                campaign_name,
            )
            if issue:
                all_issues.append(issue)

            # 2. Missing Pixel
            issue = _check_missing_pixel(campaign_obj, promoted_obj, adset_name, campaign_name)
            if issue:
                all_issues.append(issue)

            # 3. Audience Issues
            audience_issues = _check_audience_issues(targeting, adset_name, campaign_name, campaign_obj)
            all_issues.extend(audience_issues)

            # 4. Learning Phase
            issue = _check_learning_phase(adset_config, campaign_name)
            if issue:
                all_issues.append(issue)

            # 5. Delivery Blockers
            issue = _check_delivery_issues(adset_config, campaign_name)
            if issue:
                all_issues.append(issue)

            # 6. Schedule Issues
            issue = _check_schedule_issues(adset_config, camp_config)
            if issue:
                all_issues.append(issue)

    # 7. Cross-Campaign Audience Overlap
    overlap_issues = _check_audience_overlap(configurations)
    all_issues.extend(overlap_issues)

    # Sort by severity: critical first
    severity_order = {"critical": 0, "warning": 1, "info": 2}
    all_issues.sort(key=lambda x: severity_order.get(x.get("severity", "info"), 2))

    if audit_logger:
        critical_count = len([i for i in all_issues if i["severity"] == "critical"])
        warning_count = len([i for i in all_issues if i["severity"] == "warning"])
        audit_logger.log_node_complete(
            node_name="structural_audit",
            output_data={
                "total_issues": len(all_issues),
                "critical": critical_count,
                "warnings": warning_count,
                "checks_run": 7,
            },
            success=True,
        )
        for issue in all_issues[:5]:
            audit_logger.log_processing_step(
                f"[{issue['severity'].upper()}] {issue['check']}: {issue['adset']}"
            )

    logger.info(
        f"🏗️ [STRUCTURAL] Complete. Found {len(all_issues)} structural issues "
        f"({len([i for i in all_issues if i['severity']=='critical'])} critical)"
    )
    await status_logger.complete_step(f"Found {len(all_issues)} structural issues")

    return {"structural_issues": all_issues}
