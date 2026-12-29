# api/routes/meta/deep_audit.py
"""
Deep Audit & Auto-Fix API Routes

POST /api/deep-audit             — Run granular per-entity diagnosis
POST /api/auto-fix/preview       — Preview fixes without applying
POST /api/auto-fix/apply         — Apply AI-generated fixes to Meta
POST /api/auto-fix/autonomous    — Full autonomous: diagnose + fix + replace creatives
"""

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from db.session import get_async_db
from models.meta.ad_accounts import MetaAdAccount
from services.meta.meta_api import MetaAdsService
from services.meta.deep_audit_engine import run_deep_diagnosis
from services.meta.auto_fix_service import generate_fix_plan, apply_fixes, audit_and_replace

log = logging.getLogger("api.deep_audit")
router = APIRouter()


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------

class DeepAuditRequest(BaseModel):
    user_id: int
    ad_account_id: str = Field(..., description="fb_account_id e.g. 'act_123456'")
    campaign_id: Optional[str] = Field(
        None,
        description="Optional: audit a single campaign. If empty, audits all active campaigns.",
    )
    audit_report: Optional[Dict[str, Any]] = Field(
        None,
        description="Optional: pass an existing audit report to enhance with deep diagnosis.",
    )


class AutoFixApplyRequest(BaseModel):
    user_id: int
    ad_account_id: str
    campaign_id: Optional[str] = None
    fix_ids: Optional[List[int]] = Field(
        None,
        description="Optional: apply only specific fixes by index. If empty, applies all.",
    )
    audit_report: Optional[Dict[str, Any]] = None


class AutoFixAutonomousRequest(BaseModel):
    user_id: int
    ad_account_id: str = Field(..., description="fb_account_id e.g. 'act_123456'")
    campaign_id: Optional[str] = Field(
        None, description="Optional: target a single campaign."
    )
    page_id: Optional[str] = Field(
        None, description="Facebook page ID. Auto-resolved if empty."
    )
    audience_hint: str = Field(
        "general audience",
        description="Brief description of target audience for AI copy generation.",
    )


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------
async def _get_ad_account(db: AsyncSession, user_id: int, fb_account_id: str):
    clean_id = fb_account_id.replace("act_", "")
    stmt = select(MetaAdAccount).where(
        MetaAdAccount.user_id == user_id,
        MetaAdAccount.fb_account_id.in_([fb_account_id, clean_id, f"act_{clean_id}"])
    )
    result = await db.execute(stmt)
    return result.scalars().first()


# ---------------------------------------------------------------------------
# Helper to extract diagnosis from audit report
# ---------------------------------------------------------------------------
def _extract_diagnosis(audit_report: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not audit_report:
        return None
    if "diagnosis" in audit_report:
        return audit_report["diagnosis"]
    if "result" in audit_report and isinstance(audit_report["result"], dict):
        res = audit_report["result"]
        if "data" in res and isinstance(res["data"], dict):
            data = res["data"]
            if "deep_diagnosis" in data:
                return data["deep_diagnosis"]
    if "data" in audit_report and isinstance(audit_report["data"], dict):
        data = audit_report["data"]
        if "deep_diagnosis" in data:
            return data["deep_diagnosis"]
    if "auto_fixes" in audit_report and "summary" in audit_report:
        return audit_report
    return None


async def _fetch_campaigns(meta, ad_account_id, access_token, campaign_id=None):
    """Fetch campaign tree from Meta API."""
    acct = ad_account_id if ad_account_id.startswith("act_") else f"act_{ad_account_id}"

    if campaign_id:
        # Fetch single campaign with children
        campaign_fields = (
            "id,name,status,objective,daily_budget,lifetime_budget,"
            "bid_strategy,special_ad_categories"
        )
        adset_fields = (
            "id,name,status,daily_budget,lifetime_budget,targeting,"
            "optimization_goal,billing_event,bid_strategy,bid_amount,"
            "start_time,end_time"
        )
        ad_fields = "id,name,status,adset_id,creative{id,name,title,body,image_hash}"

        full_query = (
            f"{campaign_fields},"
            f"adsets.limit(100){{{adset_fields}}},"
            f"ads.limit(100){{{ad_fields}}}"
        )

        raw = await meta.get_entity_details(campaign_id, access_token, fields=full_query)

        campaign = {k: v for k, v in raw.items() if k not in ("adsets", "ads")}
        adsets = raw.get("adsets", {}).get("data", [])
        ads = raw.get("ads", {}).get("data", [])

        # Build tree
        from collections import defaultdict
        ads_by_adset = defaultdict(list)
        for ad in ads:
            ads_by_adset[str(ad.get("adset_id", ""))].append(ad)

        for adset in adsets:
            adset["ads"] = ads_by_adset.get(str(adset.get("id", "")), [])

        campaign["ad_sets"] = adsets

        # Fetch insights for metrics
        try:
            # Campaign insights
            c_insights = await meta._robust_request(
                "GET", f"{campaign_id}/insights", access_token,
                params={"fields": "spend,impressions,clicks,ctr,cpc,cpm,frequency,actions,action_values", "time_increment": 1, "limit": 90}
            )
            campaign["daily_summaries"] = _build_summaries(c_insights.get("data", []))

            # Adset insights
            for adset in adsets:
                s_id = adset.get("id")
                try:
                    s_insights = await meta._robust_request(
                        "GET", f"{s_id}/insights", access_token,
                        params={"fields": "spend,impressions,clicks,ctr,cpc,cpm,frequency,actions", "time_increment": 1, "limit": 90}
                    )
                    adset["daily_summaries"] = _build_summaries(s_insights.get("data", []))
                except Exception:
                    adset["daily_summaries"] = []

                # Ad insights
                for ad in adset.get("ads", []):
                    a_id = ad.get("id")
                    try:
                        a_insights = await meta._robust_request(
                            "GET", f"{a_id}/insights", access_token,
                            params={"fields": "spend,impressions,clicks,ctr,cpc,cpm,frequency,actions", "time_increment": 1, "limit": 90}
                        )
                        ad["daily_summaries"] = _build_summaries(a_insights.get("data", []))
                    except Exception:
                        ad["daily_summaries"] = []

        except Exception as e:
            log.warning(f"[DEEP-AUDIT] Insights fetch failed: {e}")
            campaign["daily_summaries"] = []

        return [campaign]

    else:
        # Fetch all active campaigns
        campaigns_resp = await meta._robust_request(
            "GET", f"{acct}/campaigns", access_token,
            params={"fields": "id,name,status,objective,daily_budget,bid_strategy", "effective_status": "['ACTIVE','PAUSED']", "limit": 50}
        )

        campaigns = []
        for c in campaigns_resp.get("data", []):
            # Recursively fetch each campaign's tree
            try:
                full = await _fetch_campaigns(meta, ad_account_id, access_token, c["id"])
                campaigns.extend(full)
            except Exception as e:
                log.warning(f"[DEEP-AUDIT] Failed to fetch campaign {c['id']}: {e}")
                campaigns.append(c)

        return campaigns


def _build_summaries(insights: list) -> list:
    """Build daily summaries from Meta insights response."""
    summaries = []
    for i in insights:
        conv = 0
        for a in i.get("actions", []):
            if a.get("action_type") in ("lead", "purchase", "complete_registration",
                                          "offsite_conversion.fb_pixel_lead",
                                          "offsite_conversion.fb_pixel_purchase"):
                conv += int(float(a.get("value", 0)))

        summaries.append({
            "date_start": i.get("date_start"),
            "spend": float(i.get("spend", 0)),
            "impressions": int(i.get("impressions", 0)),
            "clicks": int(i.get("clicks", 0)),
            "ctr": float(i.get("ctr", 0)),
            "cpc": float(i.get("cpc", 0)),
            "cpm": float(i.get("cpm", 0)),
            "frequency": float(i.get("frequency", 0)),
            "conversions": conv,
            "results": conv,
        })
    return summaries


# ---------------------------------------------------------------------------
# POST /api/deep-audit
# ---------------------------------------------------------------------------

@router.post("/deep-audit", tags=["Deep Audit"])
async def deep_audit_endpoint(
    request: DeepAuditRequest,
    db: AsyncSession = Depends(get_async_db),
):
    """
    Run a granular deep audit that diagnoses every campaign, ad set, and ad
    individually. Returns per-entity status, metrics, issues with root cause
    chains, and auto-fix suggestions.
    """
    ad_account = await _get_ad_account(db, request.user_id, request.ad_account_id)
    if not ad_account:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Ad account '{request.ad_account_id}' not found or access denied.",
        )

    access_token = ad_account.access_token
    meta = MetaAdsService()
    currency = getattr(ad_account, "currency", None) or "USD"

    try:
        # Use existing audit data if provided, otherwise fetch fresh
        if request.audit_report and "meta_ads_data" in request.audit_report:
            campaigns = request.audit_report["meta_ads_data"]
        else:
            campaigns = await _fetch_campaigns(
                meta, request.ad_account_id, access_token, request.campaign_id
            )

        log.info(f"[DEEP-AUDIT] Diagnosing {len(campaigns)} campaigns")

        # Run deep diagnosis
        diagnosis = run_deep_diagnosis(campaigns, currency_code=currency)

        # Generate fix plan
        fix_plan = generate_fix_plan(diagnosis, currency)

        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={
                "status": "success",
                "diagnosis": diagnosis,
                "fix_plan": fix_plan,
                "currency": currency,
            },
        )

    except Exception as e:
        log.error(f"[DEEP-AUDIT] Failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Deep audit failed: {str(e)}",
        )


# ---------------------------------------------------------------------------
# POST /api/auto-fix/preview
# ---------------------------------------------------------------------------

@router.post("/auto-fix/preview", tags=["Deep Audit"])
async def auto_fix_preview_endpoint(
    request: AutoFixApplyRequest,
    db: AsyncSession = Depends(get_async_db),
):
    """
    Preview auto-fix suggestions without applying them.
    Same as deep-audit but with cleaner fix plan output.
    """
    ad_account = await _get_ad_account(db, request.user_id, request.ad_account_id)
    if not ad_account:
        raise HTTPException(status_code=403, detail="Ad account not found or access denied.")

    access_token = ad_account.access_token
    meta = MetaAdsService()
    currency = getattr(ad_account, "currency", None) or "USD"

    try:
        diagnosis = _extract_diagnosis(request.audit_report)
        if not diagnosis:
            campaigns = await _fetch_campaigns(
                meta, request.ad_account_id, access_token, request.campaign_id
            )
            diagnosis = run_deep_diagnosis(campaigns, currency_code=currency)

        # Filter to specific fixes if requested
        if request.fix_ids is not None:
            diagnosis = dict(diagnosis)
            original_fixes = diagnosis.get("auto_fixes", [])
            filtered_fixes = [f for i, f in enumerate(original_fixes) if i in request.fix_ids]
            diagnosis["auto_fixes"] = filtered_fixes

        fix_plan = generate_fix_plan(diagnosis, currency)

        return JSONResponse(
            status_code=200,
            content={
                "status": "success",
                "fix_plan": fix_plan,
                "summary": diagnosis.get("summary", {}),
            },
        )
    except Exception as e:
        log.error(f"[AUTO-FIX-PREVIEW] Failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


# ---------------------------------------------------------------------------
# POST /api/auto-fix/apply
# ---------------------------------------------------------------------------

@router.post("/auto-fix/apply", tags=["Deep Audit"])
async def auto_fix_apply_endpoint(
    request: AutoFixApplyRequest,
    db: AsyncSession = Depends(get_async_db),
):
    """
    Apply AI-generated fixes to Meta. The system will:
    1. Run deep diagnosis (or parse from report)
    2. Generate fix plan
    3. Apply all (or selected) fixes via Meta API
    4. Log all changes to the edit history
    """
    ad_account = await _get_ad_account(db, request.user_id, request.ad_account_id)
    if not ad_account:
        raise HTTPException(status_code=403, detail="Ad account not found or access denied.")

    access_token = ad_account.access_token
    meta = MetaAdsService()
    currency = getattr(ad_account, "currency", None) or "USD"

    try:
        diagnosis = _extract_diagnosis(request.audit_report)
        if not diagnosis:
            campaigns = await _fetch_campaigns(
                meta, request.ad_account_id, access_token, request.campaign_id
            )
            diagnosis = run_deep_diagnosis(campaigns, currency_code=currency)

        # Filter to specific fixes if requested
        if request.fix_ids is not None:
            diagnosis = dict(diagnosis)
            original_fixes = diagnosis.get("auto_fixes", [])
            filtered_fixes = [f for i, f in enumerate(original_fixes) if i in request.fix_ids]
            diagnosis["auto_fixes"] = filtered_fixes

        fix_plan = generate_fix_plan(diagnosis, currency)

        if fix_plan["total_fixes"] == 0:
            return JSONResponse(
                status_code=200,
                content={
                    "status": "no_fixes_needed",
                    "message": "No automated fixes available for the current diagnosis.",
                    "diagnosis_summary": diagnosis.get("summary", {}),
                },
            )

        # Apply fixes
        apply_result = await apply_fixes(
            fix_plan=fix_plan,
            ad_account_id=request.ad_account_id,
            access_token=access_token,
            user_id=request.user_id,
            currency_code=currency,
            db=db,
        )

        return JSONResponse(
            status_code=200 if apply_result["status"] != "error" else 502,
            content={
                "status": apply_result["status"],
                "applied": apply_result,
                "diagnosis_summary": diagnosis.get("summary", {}),
                "fix_plan_summary": {
                    "total_fixes": fix_plan["total_fixes"],
                    "estimated_impact": fix_plan["estimated_impact"],
                },
            },
        )

    except Exception as e:
        log.error(f"[AUTO-FIX-APPLY] Failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Auto-fix failed: {str(e)}")


# ---------------------------------------------------------------------------
# POST /api/auto-fix/autonomous — Full Autonomous: Diagnose + Fix + Replace
# ---------------------------------------------------------------------------

@router.post("/auto-fix/autonomous", tags=["Auto-Fix"])
async def auto_fix_autonomous(
    request: AutoFixAutonomousRequest,
    db: AsyncSession = Depends(get_async_db),
):
    """
    Full autonomous optimization pipeline:
      1. Fetches campaign data from Meta
      2. Runs deep per-entity diagnosis
      3. Applies simple fixes (budget, targeting, pausing)
      4. For creative_swap fixes: AI generates new ad copy + image,
         publishes a replacement ad to the same ad set, and pauses
         the old underperforming ad

    Returns:
    {
        "status": "success" | "partial" | "error",
        "diagnosis_summary": {...},
        "applied": {...},
        "creative_replacements": {...}
    }
    """
    try:
        # 1. Validate ad account
        ad_account = await _get_ad_account(db, request.user_id, request.ad_account_id)
        if not ad_account:
            raise HTTPException(
                status_code=403,
                detail=f"Ad account '{request.ad_account_id}' not found or access denied.",
            )

        access_token = ad_account.access_token
        currency = getattr(ad_account, "currency", None) or "USD"

        # 2. Fetch campaign data from Meta
        meta = MetaAdsService()
        campaigns = await _fetch_campaigns(
            meta, request.ad_account_id, access_token, request.campaign_id
        )

        if not campaigns:
            return JSONResponse(
                status_code=200,
                content={
                    "status": "no_data",
                    "message": "No active campaigns found to optimize.",
                },
            )

        # 3. Build objective analysis
        objective_analysis = []
        for c in campaigns:
            objective_analysis.append({
                "campaign_id": c.get("campaign_id"),
                "campaign_name": c.get("campaign_name"),
                "objective": c.get("objective", "OUTCOME_AWARENESS"),
            })

        # 4. Run full autonomous pipeline
        result = await audit_and_replace(
            campaigns=campaigns,
            objective_analysis=objective_analysis,
            ad_account_id=request.ad_account_id,
            access_token=access_token,
            user_id=request.user_id,
            page_id=request.page_id or "",
            currency_code=currency,
            audience_hint=request.audience_hint,
            db=db,
        )

        # Determine overall status
        applied_status = (result.get("applied") or {}).get("status", "none")
        replacement_status = (result.get("creative_replacements") or {}).get("status", "none")

        if applied_status == "success" and replacement_status in ("success", "none"):
            overall = "success"
        elif applied_status == "error" and replacement_status == "error":
            overall = "error"
        else:
            overall = "partial"

        return JSONResponse(
            status_code=200 if overall != "error" else 502,
            content={
                "status": overall,
                "diagnosis_summary": result.get("diagnosis", {}).get("summary", {}),
                "fix_plan": {
                    "total_fixes": result.get("fix_plan", {}).get("total_fixes", 0),
                    "estimated_impact": result.get("fix_plan", {}).get("estimated_impact", ""),
                },
                "applied": result.get("applied"),
                "creative_replacements": result.get("creative_replacements"),
            },
        )

    except HTTPException:
        raise
    except Exception as e:
        log.error(f"[AUTONOMOUS] Full autonomous pipeline failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Autonomous optimization failed: {str(e)}",
        )
