# services/meta/auto_fix_service.py
"""
Auto-Fix Service — AI-Powered Campaign Optimization

Takes deep audit diagnosis results and generates + applies concrete
fixes via the Meta API. Uses the existing edit infrastructure
(campaign_edit_service.py) to apply changes.

Two modes:
  1. Preview — Returns fixes without applying (for user review)
  2. Apply   — Executes fixes via Meta API and logs changes
"""

import logging
from typing import Any, Dict, List, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from services.meta.meta_api import MetaAdsService
from services.meta.deep_audit_engine import run_deep_diagnosis
from utils.currency import get_currency_multiplier

log = logging.getLogger("auto_fix_service")


# ---------------------------------------------------------------------------
# 1. Generate fix plan from diagnosis
# ---------------------------------------------------------------------------
def generate_fix_plan(
    diagnosis: Dict[str, Any],
    currency_code: str = "USD",
) -> Dict[str, Any]:
    """
    Takes the output of run_deep_diagnosis() and produces a structured
    fix plan grouped by entity type.

    Returns:
    {
        "campaign_fixes": [
            {"entity_id": "...", "entity_name": "...", "updates": {...}, "reason": "..."}
        ],
        "adset_fixes": [...],
        "ad_fixes": [...],
        "total_fixes": int,
        "estimated_impact": str,
    }
    """
    campaign_fixes = []
    adset_fixes = []
    ad_fixes = []

    for fix in diagnosis.get("auto_fixes", []):
        entry = {
            "entity_id": fix["entity_id"],
            "entity_name": fix["entity_name"],
            "fix_type": fix["fix_type"],
            "updates": fix["payload"],
            "reason": fix["description"],
            "issue_title": fix["issue_title"],
            "severity": fix["severity"],
            "evidence": fix.get("evidence", ""),
            "root_cause": fix.get("root_cause", ""),
        }

        if fix["entity_type"] == "campaign":
            campaign_fixes.append(entry)
        elif fix["entity_type"] == "adset":
            adset_fixes.append(entry)
        elif fix["entity_type"] == "ad":
            ad_fixes.append(entry)

    total = len(campaign_fixes) + len(adset_fixes) + len(ad_fixes)

    # Estimate impact
    critical_fixes = sum(1 for f in diagnosis.get("auto_fixes", []) if f["severity"] == "critical")
    if critical_fixes > 0:
        impact = f"Fixing {critical_fixes} critical issue(s) could significantly improve delivery and performance"
    elif total > 0:
        impact = f"{total} optimization(s) available to improve campaign performance"
    else:
        impact = "No automated fixes needed — campaigns are performing well"

    return {
        "campaign_fixes": campaign_fixes,
        "adset_fixes": adset_fixes,
        "ad_fixes": ad_fixes,
        "total_fixes": total,
        "estimated_impact": impact,
    }


# ---------------------------------------------------------------------------
# 2. Apply fixes via Meta API
# ---------------------------------------------------------------------------
async def apply_fixes(
    fix_plan: Dict[str, Any],
    ad_account_id: str,
    access_token: str,
    user_id: int,
    currency_code: str = "USD",
    db: AsyncSession = None,
) -> Dict[str, Any]:
    """
    Apply the fix plan to Meta via the API.

    Returns per-fix success/failure results and overall status.
    """
    meta = MetaAdsService()
    multiplier = get_currency_multiplier(currency_code)

    results = []
    success_count = 0
    error_count = 0

    # --- Apply campaign fixes ---
    for fix in fix_plan.get("campaign_fixes", []):
        entity_id = fix["entity_id"]
        updates = dict(fix["updates"])

        if not updates:
            results.append({
                "entity_type": "campaign",
                "entity_id": entity_id,
                "entity_name": fix["entity_name"],
                "status": "success",
                "applied": {},
                "reason": fix["reason"] + " (Manual action required)",
            })
            success_count += 1
            log.info(f"[AUTO-FIX] ℹ️ Campaign {entity_id}: No API changes (Manual action)")
            continue

        # Convert budget fields to minor units
        for bfield in ("daily_budget", "lifetime_budget", "spend_cap"):
            if bfield in updates:
                updates[bfield] = int(float(updates[bfield]) * multiplier)

        try:
            await meta.update_campaign(entity_id, access_token, updates)
            results.append({
                "entity_type": "campaign",
                "entity_id": entity_id,
                "entity_name": fix["entity_name"],
                "status": "success",
                "applied": updates,
                "reason": fix["reason"],
            })
            success_count += 1
            log.info(f"[AUTO-FIX] ✅ Campaign {entity_id}: {list(updates.keys())}")
        except Exception as e:
            results.append({
                "entity_type": "campaign",
                "entity_id": entity_id,
                "entity_name": fix["entity_name"],
                "status": "error",
                "error": str(e),
                "reason": fix["reason"],
            })
            error_count += 1
            log.error(f"[AUTO-FIX] ❌ Campaign {entity_id}: {e}")

    # --- Apply adset fixes ---
    for fix in fix_plan.get("adset_fixes", []):
        entity_id = fix["entity_id"]
        updates = dict(fix["updates"])

        if not updates:
            results.append({
                "entity_type": "adset",
                "entity_id": entity_id,
                "entity_name": fix["entity_name"],
                "status": "success",
                "applied": {},
                "reason": fix["reason"] + " (Manual action required)",
            })
            success_count += 1
            log.info(f"[AUTO-FIX] ℹ️ AdSet {entity_id}: No API changes (Manual action)")
            continue

        for bfield in ("daily_budget", "lifetime_budget", "bid_amount"):
            if bfield in updates:
                updates[bfield] = int(float(updates[bfield]) * multiplier)

        # Handle targeting updates — need to merge with existing
        if any(k in updates for k in ("age_min", "age_max")):
            try:
                current = await meta.get_entity_details(
                    entity_id, access_token, fields="targeting"
                )
                targeting = current.get("targeting", {})
                # Strip read-only fields
                for rf in ("age_range", "brand_safety_content_filter_levels",
                            "targeting_automation", "id"):
                    targeting.pop(rf, None)

                if "age_min" in updates:
                    targeting["age_min"] = updates.pop("age_min")
                if "age_max" in updates:
                    targeting["age_max"] = updates.pop("age_max")

                updates["targeting"] = targeting
            except Exception as e:
                log.warning(f"[AUTO-FIX] Could not merge targeting for {entity_id}: {e}")

        try:
            await meta.update_ad_set(entity_id, access_token, updates)
            results.append({
                "entity_type": "adset",
                "entity_id": entity_id,
                "entity_name": fix["entity_name"],
                "status": "success",
                "applied": {k: v for k, v in updates.items() if k != "access_token"},
                "reason": fix["reason"],
            })
            success_count += 1
            log.info(f"[AUTO-FIX] ✅ AdSet {entity_id}: {list(updates.keys())}")
        except Exception as e:
            results.append({
                "entity_type": "adset",
                "entity_id": entity_id,
                "entity_name": fix["entity_name"],
                "status": "error",
                "error": str(e),
                "reason": fix["reason"],
            })
            error_count += 1
            log.error(f"[AUTO-FIX] ❌ AdSet {entity_id}: {e}")

    # --- Apply ad fixes ---
    for fix in fix_plan.get("ad_fixes", []):
        entity_id = fix["entity_id"]
        updates = dict(fix["updates"])

        if not updates:
            results.append({
                "entity_type": "ad",
                "entity_id": entity_id,
                "entity_name": fix["entity_name"],
                "status": "success",
                "applied": {},
                "reason": fix["reason"] + " (Manual action required)",
            })
            success_count += 1
            log.info(f"[AUTO-FIX] ℹ️ Ad {entity_id}: No API changes (Manual action)")
            continue

        try:
            await meta.update_ad(entity_id, access_token, updates)
            results.append({
                "entity_type": "ad",
                "entity_id": entity_id,
                "entity_name": fix["entity_name"],
                "status": "success",
                "applied": updates,
                "reason": fix["reason"],
            })
            success_count += 1
            log.info(f"[AUTO-FIX] ✅ Ad {entity_id}: {list(updates.keys())}")
        except Exception as e:
            results.append({
                "entity_type": "ad",
                "entity_id": entity_id,
                "entity_name": fix["entity_name"],
                "status": "error",
                "error": str(e),
                "reason": fix["reason"],
            })
            error_count += 1
            log.error(f"[AUTO-FIX] ❌ Ad {entity_id}: {e}")

    # --- Log edits to DB ---
    if db:
        try:
            from models.meta.campaign_edit_log import CampaignEditLog

            for r in results:
                if r["status"] == "success":
                    entry = CampaignEditLog(
                        user_id=user_id,
                        entity_type=r["entity_type"],
                        entity_fb_id=r["entity_id"],
                        field_name="auto_fix",
                        old_value=None,
                        new_value=r.get("applied", {}),
                        status="success",
                        ad_account_id=ad_account_id,
                        campaign_fb_id="",
                    )
                    db.add(entry)
            await db.commit()
        except Exception as e:
            log.error(f"[AUTO-FIX] Failed to log edits: {e}")

    overall = "success" if error_count == 0 else ("partial" if success_count > 0 else "error")

    return {
        "status": overall,
        "total_applied": success_count,
        "total_failed": error_count,
        "total_fixes": success_count + error_count,
        "results": results,
    }


# ---------------------------------------------------------------------------
# 3. Full audit-to-fix pipeline
# ---------------------------------------------------------------------------
async def audit_and_fix(
    campaigns: List[Dict[str, Any]],
    objective_analysis: List[Dict[str, Any]],
    ad_account_id: str,
    access_token: str,
    user_id: int,
    currency_code: str = "USD",
    auto_apply: bool = False,
    db: AsyncSession = None,
) -> Dict[str, Any]:
    """
    Complete pipeline: diagnose → generate fixes → optionally apply.

    Args:
        auto_apply: If True, applies fixes immediately.
                    If False, returns preview only.

    Returns full diagnosis + fix plan + (optional) apply results.
    """
    # Step 1: Deep diagnosis
    diagnosis = run_deep_diagnosis(campaigns, objective_analysis, currency_code)

    # Step 2: Generate fix plan
    fix_plan = generate_fix_plan(diagnosis, currency_code)

    result = {
        "diagnosis": diagnosis,
        "fix_plan": fix_plan,
        "applied": None,
    }

    # Step 3: Apply if requested
    if auto_apply and fix_plan["total_fixes"] > 0:
        apply_result = await apply_fixes(
            fix_plan=fix_plan,
            ad_account_id=ad_account_id,
            access_token=access_token,
            user_id=user_id,
            currency_code=currency_code,
            db=db,
        )
        result["applied"] = apply_result

    return result


# ---------------------------------------------------------------------------
# 4. Full autonomous pipeline — diagnose + fix + replace creatives
# ---------------------------------------------------------------------------
async def audit_and_replace(
    campaigns: List[Dict[str, Any]],
    objective_analysis: List[Dict[str, Any]],
    ad_account_id: str,
    access_token: str,
    user_id: int,
    page_id: str = "",
    currency_code: str = "USD",
    audience_hint: str = "general audience",
    db: AsyncSession = None,
) -> Dict[str, Any]:
    """
    Complete AUTONOMOUS pipeline:
      1. Deep diagnosis
      2. Generate fix plan
      3. Apply simple fixes (budget, targeting, pausing)
      4. For creative_swap fixes: AI generates new ad copy + image → publishes
         replacement ad to same ad set → pauses old ad

    This is the "full auto" mode — the AI agent handles everything end to end.

    Returns:
    {
        "diagnosis": {...},
        "fix_plan": {...},
        "applied": {...},
        "creative_replacements": {...},
    }
    """
    from services.meta.creative_replacement_service import batch_replace_underperforming_ads

    # Step 1: Deep diagnosis
    diagnosis = run_deep_diagnosis(campaigns, objective_analysis, currency_code)

    # Step 2: Generate fix plan
    fix_plan = generate_fix_plan(diagnosis, currency_code)

    result = {
        "diagnosis": diagnosis,
        "fix_plan": fix_plan,
        "applied": None,
        "creative_replacements": None,
    }

    if fix_plan["total_fixes"] == 0:
        log.info("[AUTONOMOUS] No fixes needed — campaigns are performing well")
        return result

    # Step 3: Apply simple fixes (budget adjustments, targeting, pausing)
    apply_result = await apply_fixes(
        fix_plan=fix_plan,
        ad_account_id=ad_account_id,
        access_token=access_token,
        user_id=user_id,
        currency_code=currency_code,
        db=db,
    )
    result["applied"] = apply_result

    # Step 4: Creative replacements for creative_swap fixes
    auto_fixes = diagnosis.get("auto_fixes", [])
    creative_swap_fixes = [f for f in auto_fixes if f.get("fix_type") == "creative_swap"]

    if creative_swap_fixes:
        log.info(f"[AUTONOMOUS] Running creative replacement for {len(creative_swap_fixes)} ads")

        # Resolve page_id if not provided
        if not page_id:
            try:
                meta = MetaAdsService()
                pages = await meta.get_facebook_pages(access_token)
                if pages:
                    page_id = pages[0].get("id", "")
                    log.info(f"[AUTONOMOUS] Resolved page_id: {page_id}")
            except Exception as e:
                log.warning(f"[AUTONOMOUS] Could not resolve page_id: {e}")

        if page_id:
            # Get ad diagnoses for lookup
            ad_diagnoses = diagnosis.get("ad_diagnoses", [])

            # Extract objective from first campaign diagnosis
            objective = "OUTCOME_AWARENESS"
            campaign_diags = diagnosis.get("campaign_diagnoses", [])
            if campaign_diags:
                objective = campaign_diags[0].get("objective", "OUTCOME_AWARENESS")

            replacement_result = await batch_replace_underperforming_ads(
                fixes=creative_swap_fixes,
                ad_diagnoses=ad_diagnoses,
                ad_account_id=ad_account_id,
                access_token=access_token,
                page_id=page_id,
                objective=objective,
                audience_hint=audience_hint,
            )
            result["creative_replacements"] = replacement_result
        else:
            log.error("[AUTONOMOUS] Cannot create replacement ads without page_id")
            result["creative_replacements"] = {
                "status": "error",
                "error": "No Facebook page found. Cannot create replacement ads.",
            }

    return result
