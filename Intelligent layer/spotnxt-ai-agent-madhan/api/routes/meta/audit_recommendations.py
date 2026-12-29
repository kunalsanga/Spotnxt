# api/routes/audit_recommendations.py
"""
Audit-Based Campaign Optimization API Routes

POST /api/audit-recommendations  — Generate field-level recommendations from audit
POST /api/apply-recommendations  — Apply user-selected recommendations to Meta
"""

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from db.session import get_async_db
from services.meta.meta_api import MetaAdsService
from services.recommendation_engine import generate_recommendations

log = logging.getLogger("api.audit_recommendations")
router = APIRouter()


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------

class AuditRecommendationsRequest(BaseModel):
    user_id:       int
    ad_account_id: str = Field(..., description="fb_account_id e.g. 'act_123456'")
    campaign_id:   str = Field(..., description="fb_campaign_id to analyze")
    audit_report:  Optional[Dict[str, Any]] = Field(
        None,
        description=(
            "The ai_generated_report from the latest audit. "
            "If not provided, the endpoint will return current values only (no recommendations)."
        ),
    )


class SelectedChange(BaseModel):
    entity_type:   str = Field(..., description="'campaign', 'adset', or 'ad'")
    entity_id:     str = Field(..., description="The fb entity ID to update")
    field:         str = Field(..., description="Field name to change, e.g. 'daily_budget', 'targeting.age_min'")
    new_value:     Any = Field(..., description="The recommended value to apply")


class ApplyRecommendationsRequest(BaseModel):
    user_id:         int
    ad_account_id:   str = Field(..., description="fb_account_id")
    selected_changes: List[SelectedChange] = Field(
        ...,
        description="List of changes the user selected to apply",
        min_length=1,
    )


# ---------------------------------------------------------------------------
# Helper: ownership check
# ---------------------------------------------------------------------------

async def _get_ad_account(db: AsyncSession, user_id: int, fb_account_id: str):
    """Check ownership and return ad account record."""
    from models.meta.ad_accounts import MetaAdAccount
    from sqlalchemy import select

    clean_id = fb_account_id.replace("act_", "")
    stmt = select(MetaAdAccount).where(
        MetaAdAccount.user_id == user_id,
        MetaAdAccount.fb_account_id.in_([fb_account_id, clean_id, f"act_{clean_id}"])
    )
    result = await db.execute(stmt)
    return result.scalars().first()


# ---------------------------------------------------------------------------
# POST /api/audit-recommendations
# ---------------------------------------------------------------------------

@router.post("/audit-recommendations", tags=["Campaign Optimization"])
async def audit_recommendations_endpoint(
    request: AuditRecommendationsRequest,
    db: AsyncSession = Depends(get_async_db),
):
    """
    Fetch current campaign/adset/ad settings from Meta and generate
    field-level recommendations based on the audit report.

    Returns current values + recommended changes per entity for the
    frontend to render side-by-side.
    """
    # Ownership check
    ad_account = await _get_ad_account(db, request.user_id, request.ad_account_id)
    if not ad_account:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Ad account '{request.ad_account_id}' not found or access denied.",
        )

    access_token = ad_account.access_token
    meta = MetaAdsService()

    try:
        # Fetch current live data from Meta
        campaign_details = await meta.get_campaign_details(request.campaign_id, access_token)
        adsets = await meta.get_adsets_for_campaign(request.campaign_id, access_token)
        ads = await meta.get_ads_for_campaign(request.campaign_id, access_token)

        log.info(
            f"[RECOMMEND] Fetched campaign={request.campaign_id} "
            f"adsets={len(adsets)} ads={len(ads)}"
        )

        # If no audit report provided, return just the current values
        if not request.audit_report:
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={
                    "status": "success",
                    "campaign": {
                        "entity_id": campaign_details.get("id"),
                        "entity_name": campaign_details.get("name"),
                        "entity_type": "campaign",
                        "current": campaign_details,
                        "recommendations": [],
                    },
                    "adsets": [
                        {
                            "entity_id": a.get("id"),
                            "entity_name": a.get("name"),
                            "entity_type": "adset",
                            "current": a,
                            "recommendations": [],
                        }
                        for a in adsets
                    ],
                    "ads": [
                        {
                            "entity_id": a.get("id"),
                            "entity_name": a.get("name"),
                            "entity_type": "ad",
                            "current": a,
                            "recommendations": [],
                        }
                        for a in ads
                    ],
                    "total_recommendations": 0,
                },
            )

        # Generate recommendations
        # Normalize audit_report: handle both full response wrapper and data-only formats
        audit_data = request.audit_report
        # If user passed the full task response (has result.data), extract the actual report
        if "result" in audit_data and isinstance(audit_data.get("result"), dict):
            audit_data = audit_data["result"].get("data", audit_data["result"])
        # If it has the "data" key directly (another wrapper variant)
        elif "data" in audit_data and "issues" not in audit_data and isinstance(audit_data.get("data"), dict):
            audit_data = audit_data["data"]

        log.info(f"[RECOMMEND] Audit report keys: {list(audit_data.keys())}")

        recommendations = await generate_recommendations(
            audit_report=audit_data,
            campaign_details=campaign_details,
            adsets=adsets,
            ads=ads,
            currency_code=ad_account.currency or "USD",
        )

        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={
                "status": "success",
                **recommendations,
            },
        )

    except Exception as e:
        log.error(f"[RECOMMEND] Failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to generate recommendations: {str(e)}",
        )


# ---------------------------------------------------------------------------
# POST /api/apply-recommendations
# ---------------------------------------------------------------------------

@router.post("/apply-recommendations", tags=["Campaign Optimization"])
async def apply_recommendations_endpoint(
    request: ApplyRecommendationsRequest,
    db: AsyncSession = Depends(get_async_db),
):
    """
    Apply user-selected recommendations to Meta.
    Each selected change specifies the entity type, entity ID, field, and new value.

    Returns per-change success/failure status.
    """
    # Ownership check
    ad_account = await _get_ad_account(db, request.user_id, request.ad_account_id)
    if not ad_account:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Ad account '{request.ad_account_id}' not found or access denied.",
        )

    access_token = ad_account.access_token
    meta = MetaAdsService()

    results = []
    success_count = 0
    error_count = 0

    # Group changes by entity type and ID for efficient batch updates
    entity_changes: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for change in request.selected_changes:
        key = f"{change.entity_type}:{change.entity_id}"
        if key not in entity_changes:
            entity_changes[key] = {
                "entity_type": change.entity_type,
                "entity_id": change.entity_id,
                "updates": {},
            }

        # Handle nested fields like 'targeting.age_min'
        field = change.field
        value = change.new_value

        if "." in field:
            # Nested field — we need to build a nested dict
            parts = field.split(".")
            if len(parts) == 2:
                parent, child = parts
                if parent not in entity_changes[key]["updates"]:
                    entity_changes[key]["updates"][parent] = {}
                entity_changes[key]["updates"][parent][child] = value
            else:
                entity_changes[key]["updates"][field] = value
        else:
            entity_changes[key]["updates"][field] = value

    # ----- helper to call the right Meta update method -----
    async def _apply_update(etype: str, eid: str, payload: dict):
        if etype == "campaign":
            await meta.update_campaign(eid, access_token, payload)
        elif etype == "adset":
            await meta.update_ad_set(eid, access_token, payload)
        elif etype == "ad":
            await meta.update_ad(eid, access_token, payload)
        else:
            raise ValueError(f"Unknown entity type: {etype}")

    # ----- helper to merge full targeting from Meta -----
    async def _prepare_targeting(entity_id: str, partial: dict) -> dict:
        current_adset = await meta.get_entity_details(
            entity_id, access_token, fields="targeting",
        )
        full = current_adset.get("targeting", {})
        # Strip read-only fields Meta returns but rejects on writes
        for rf in ("age_range", "brand_safety_content_filter_levels",
                    "targeting_automation", "id"):
            full.pop(rf, None)
        full.update(partial)
        return full

    # Apply each entity's changes
    for key, change_group in entity_changes.items():
        entity_type = change_group["entity_type"]
        entity_id = change_group["entity_id"]
        updates = change_group["updates"]

        # Pre-process: merge targeting if needed
        if "targeting" in updates and entity_type == "adset":
            try:
                updates["targeting"] = await _prepare_targeting(
                    entity_id, updates["targeting"]
                )
                log.info(f"[APPLY] Merged targeting for adset {entity_id}")
            except Exception as e:
                log.error(f"[APPLY] ❌ Failed to fetch targeting for {entity_id}: {e}")

        # --- Attempt 1: batch all fields in one call ---
        try:
            await _apply_update(entity_type, entity_id, updates)

            safe_updates = {k: v for k, v in updates.items() if k != "access_token"}
            results.append({
                "entity_type": entity_type,
                "entity_id": entity_id,
                "status": "success",
                "applied_changes": safe_updates,
            })
            success_count += 1
            log.info(f"[APPLY] ✅ Updated {entity_type} {entity_id}: {list(updates.keys())}")

        except Exception as batch_err:
            # --- Attempt 2: retry each field individually ---
            if len(updates) > 1:
                log.warning(
                    f"[APPLY] Batch failed for {entity_type} {entity_id}, "
                    f"retrying {len(updates)} fields individually: {batch_err}"
                )
                for field_name, field_value in updates.items():
                    try:
                        await _apply_update(entity_type, entity_id, {field_name: field_value})
                        results.append({
                            "entity_type": entity_type,
                            "entity_id": entity_id,
                            "status": "success",
                            "field": field_name,
                            "applied_changes": {field_name: field_value}
                                if field_name != "access_token" else {},
                        })
                        success_count += 1
                        log.info(f"[APPLY] ✅ Individual update {entity_type} {entity_id}.{field_name}")
                    except Exception as field_err:
                        results.append({
                            "entity_type": entity_type,
                            "entity_id": entity_id,
                            "status": "error",
                            "field": field_name,
                            "error": str(field_err),
                        })
                        error_count += 1
                        log.error(f"[APPLY] ❌ Failed {entity_type} {entity_id}.{field_name}: {field_err}")
            else:
                # Only one field and it failed — just report the error
                results.append({
                    "entity_type": entity_type,
                    "entity_id": entity_id,
                    "status": "error",
                    "error": str(batch_err),
                })
                error_count += 1
                log.error(f"[APPLY] ❌ Failed {entity_type} {entity_id}: {batch_err}")

    overall_status = "success" if error_count == 0 else ("partial" if success_count > 0 else "error")

    return JSONResponse(
        status_code=status.HTTP_200_OK if overall_status != "error" else status.HTTP_502_BAD_GATEWAY,
        content={
            "status": overall_status,
            "total_changes": len(request.selected_changes),
            "success_count": success_count,
            "error_count": error_count,
            "results": results,
        },
    )
