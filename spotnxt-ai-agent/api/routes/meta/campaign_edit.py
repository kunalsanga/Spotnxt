# api/routes/campaign_edit.py
"""
Campaign Edit API Routes

POST /api/edit-campaign        — Legacy: Apply flat changes to an existing campaign
POST /api/edit-campaign-v2     — Enhanced: Granular per-entity changes + creative swaps
GET  /api/campaign/{id}/editable — Fetch full campaign tree for pre-populating edit forms
POST /api/swap-creative        — Dedicated creative swap (new copy/image → new creative → patch ad)
GET  /api/campaign/{id}/edit-history — Fetch edit audit trail
POST /api/generate-campaign    — AI campaign generation (unchanged)
POST /api/regenerate-creative  — Regenerate ad image (unchanged)
POST /api/regenerate-ad-image-prompt — Regenerate image prompt (unchanged)
"""

import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from db.session import get_async_db
from services.meta.campaign_publisher import edit_campaign
from services.meta.campaign_edit_service import (
    edit_campaign_v2,
    get_campaign_editable,
    get_edit_history,
    CreativeSwapService,
    EditValidator,
)
from services.meta.campaign_generator import (
    generate_campaign_from_goal,
    generate_campaign_from_url,
    regenerate_ad_image_prompt,
)
from services.meta.meta_api import MetaAdsService
from services.policy_guard.ad_copy_validator import evaluate_ad_policy
from models.meta.ad_accounts import MetaAdAccount
from models.brand_profile import BrandProfile
from sqlalchemy import select

log = logging.getLogger("api.campaign_edit")
router = APIRouter()


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------

class EditCampaignRequest(BaseModel):
    user_id:       int
    ad_account_id: str = Field(..., description="fb_account_id e.g. 'act_123456' or '123456'")
    campaign_id:   Optional[str] = None
    adset_id:      Optional[str] = None
    ad_id:         Optional[str] = None
    changes:       Dict[str, Any] = Field(
        ...,
        description=(
            "Fields to update. Campaign fields: name, status, objective. "
            "Ad set fields: daily_budget, targeting, billing_event, optimization_goal. "
            "Ad fields: name, status."
        ),
        examples=[{"daily_budget": 5000, "ad_copy": {"headline": "New Headline"}}],
    )
    campaign_name: Optional[str] = None
    objective:     Optional[str] = None


# --- V2 schemas ---

class CampaignChanges(BaseModel):
    campaign_id: str
    updates: Dict[str, Any] = Field(..., description="Campaign-level field updates")

class AdSetChanges(BaseModel):
    adset_id: str
    updates: Dict[str, Any] = Field(..., description="Ad set-level field updates")

class AdChanges(BaseModel):
    ad_id: str
    updates: Dict[str, Any] = Field(..., description="Ad-level field updates")

class CreativeSwapRequest(BaseModel):
    ad_id: str
    ad_copy: Dict[str, Any] = Field(default_factory=dict, description="New ad copy: primary_text, headline, description")
    creative: Dict[str, Any] = Field(default_factory=dict, description="image_hash, video_id, destination_url, call_to_action")
    page_id: Optional[str] = None
    objective: str = "OUTCOME_TRAFFIC"

class EditCampaignV2Request(BaseModel):
    user_id: int
    ad_account_id: str
    currency: str = "USD"
    campaign_fb_id: Optional[str] = Field(None, description="Parent campaign ID for grouping in edit log")
    objective: Optional[str] = Field("OUTCOME_TRAFFIC", description="Campaign objective for targeting transform")
    campaign_changes: Optional[CampaignChanges] = None
    adset_changes: List[AdSetChanges] = Field(default_factory=list)
    ad_changes: List[AdChanges] = Field(default_factory=list)
    creative_swaps: List[CreativeSwapRequest] = Field(default_factory=list)

class SwapCreativeRequest(BaseModel):
    user_id: int
    ad_account_id: str
    ad_id: str
    ad_copy: Dict[str, Any] = Field(default_factory=dict)
    creative: Dict[str, Any] = Field(default_factory=dict)
    page_id: Optional[str] = None
    objective: str = "OUTCOME_TRAFFIC"

class FetchEditableRequest(BaseModel):
    user_id: int
    ad_account_id: str
    campaign_id: str

class GenerateCampaignRequest(BaseModel):
    user_id:             int
    ad_account_id:       Optional[str] = Field(None, description="Meta Ad Account ID (e.g. 'act_123456') — used to auto-fetch currency and location")
    access_token:        Optional[str] = Field(None, description="Meta access token for the ad account — if provided, skips DB lookup entirely")
    # Either product_url OR business_goal is required (validated in handler)
    product_url:         Optional[str] = Field(None, description="Product page URL to scrape")
    business_goal:       Optional[str] = Field(None, description="E.g. 'get more leads for my gym'")
    target_audience:     str = Field("general audience", description="Who you want to reach")
    total_overall_budget: float = Field(20.0, ge=1.0, description="Overall total budget in local currency")
    currency_code:       str = Field("USD", description="3-letter currency code, e.g. 'INR', 'USD'")
    location:            str = Field("IN", description="2-letter country code, e.g. 'IN', 'US'")
    state:               Optional[str] = Field(None, description="State/Region name")
    district:            Optional[str] = Field(None, description="District name")
    city:                Optional[Any] = Field(None, description="City name(s) — single string 'Chennai' or comma-separated 'Chennai,Trichy' or a list ['Chennai', 'Trichy']")
    pincode:             Optional[Any] = Field(None, description="Pincode/Zip code(s)")
    custom_locations:    Optional[List[Dict[str, Any]]] = Field(None, description="List of custom locations. Example: [{'latitude': 10.7, 'longitude': 79.1, 'radius': 10.0, 'distance_unit': 'kilometer'}]")
    creative_preference: str = Field("image ad", description="E.g. 'image ad', 'video ad', 'carousel'")
    objective:           Optional[str] = Field(None, description="Preferred Meta Ads objective, e.g. 'SALES', 'LEADS', 'AWARENESS', 'TRAFFIC'")
    custom_instructions: Optional[str] = Field(None, description="Specific instructions for the AI on focus, creatives, angles, etc.")
    adset_count:         Optional[int] = Field(None, description="Explicit number of ad sets to generate. If None, AI decides.")
    ads_per_set:         Optional[int] = Field(None, description="Explicit number of ads per ad set to generate. If None, AI decides.")
    num_ad_sets:         Optional[int] = Field(None, description="Alias for adset_count")
    num_ads_per_ad_set:  Optional[int] = Field(None, description="Alias for ads_per_set")
    brand_profile_id:    Optional[str] = Field(None, description="Optional Brand Profile UUID to inject DNA")
    product_image_b64:   Optional[str] = Field(None, description="Base64 encoded product image passed from frontend (skips AI scraping)")
    duration_days:       Optional[int] = Field(None, description="Duration in days for the campaign. If not provided, AI defaults to 7.")

class RegenerateAdImagePromptRequest(BaseModel):
    product_title:       str
    ad_copy_text:        str
    hook:                str = ""
    copy_angle:          str = ""
    pain_point:          str = ""
    custom_instructions: Optional[str] = None

class RegenerateCreativeRequest(BaseModel):
    user_id:       int
    ad_account_id: str
    prompt:        str


# ---------------------------------------------------------------------------
# POST /api/edit-campaign (legacy — kept for backward compat)
# ---------------------------------------------------------------------------

@router.post("/edit-campaign", tags=["Campaign Edit"])
async def edit_campaign_endpoint(
    request: EditCampaignRequest,
    db:      AsyncSession = Depends(get_async_db),
):
    """Legacy edit endpoint. Use /api/edit-campaign-v2 for full capabilities."""
    if not any([request.campaign_id, request.adset_id, request.ad_id]):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="At least one of campaign_id, adset_id, or ad_id must be provided.",
        )
    payload = {
        "ad_account_id": request.ad_account_id,
        "campaign_id":   request.campaign_id,
        "adset_id":      request.adset_id,
        "ad_id":         request.ad_id,
        "changes":       request.changes,
        "campaign_name": request.campaign_name or "edited campaign",
        "objective":     request.objective or "OUTCOME_TRAFFIC",
    }
    result = await edit_campaign(payload=payload, db=db, user_id=request.user_id)
    if result["status"] == "success":
        return JSONResponse(status_code=status.HTTP_200_OK, content=result)
    elif result["status"] == "rejected":
        return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content=result)
    else:
        return JSONResponse(status_code=status.HTTP_502_BAD_GATEWAY, content=result)


# ---------------------------------------------------------------------------
# POST /api/edit-campaign-v2
# ---------------------------------------------------------------------------

@router.post("/edit-campaign-v2", tags=["Campaign Edit"])
async def edit_campaign_v2_endpoint(
    request: EditCampaignV2Request,
    db:      AsyncSession = Depends(get_async_db),
):
    """
    Enhanced campaign edit with granular per-entity changes + creative swaps.

    Supports editing:
    - Campaign: name, status, daily_budget (CBO), lifetime_budget, bid_strategy, spend_cap, special_ad_categories
    - Ad Sets: name, status, daily_budget, lifetime_budget, bid_amount, bid_strategy, targeting,
               optimization_goal, billing_event, start_time, end_time, adset_schedule, pacing_type
    - Ads: name, status
    - Creative Swaps: primary_text, headline, description, CTA, destination_url, image, video
    """
    payload = {
        "ad_account_id": request.ad_account_id,
        "currency": request.currency,
        "campaign_fb_id": request.campaign_fb_id or "",
        "objective": request.objective or "OUTCOME_TRAFFIC",
        "campaign_changes": request.campaign_changes.model_dump() if request.campaign_changes else None,
        "adset_changes": [ac.model_dump() for ac in request.adset_changes],
        "ad_changes": [ac.model_dump() for ac in request.ad_changes],
        "creative_swaps": [cs.model_dump() for cs in request.creative_swaps],
    }
    result = await edit_campaign_v2(payload=payload, db=db, user_id=request.user_id)

    status_map = {"success": 200, "partial_success": 200, "error": 502}
    http_status = status_map.get(result["status"], 502)
    return JSONResponse(status_code=http_status, content=result)


# ---------------------------------------------------------------------------
# GET /api/campaign/{campaign_fb_id}/editable
# ---------------------------------------------------------------------------

@router.post("/campaign/editable", tags=["Campaign Edit"])
async def get_campaign_editable_endpoint(
    request: FetchEditableRequest,
    db:      AsyncSession = Depends(get_async_db),
):
    """
    Fetch the full current state of a campaign and all children (ad sets, ads, creatives)
    from Meta's live API. Used to pre-populate edit forms.
    """
    # Validate ownership
    ad_account = await db.execute(
        select(MetaAdAccount).where(
            MetaAdAccount.fb_account_id == request.ad_account_id,
            MetaAdAccount.user_id == request.user_id,
        )
    )
    ad_account = ad_account.scalar_one_or_none()
    if not ad_account:
        raise HTTPException(status_code=404, detail="Ad account not found or access denied.")

    try:
        result = await get_campaign_editable(
            campaign_fb_id=request.campaign_id,
            ad_account_id=request.ad_account_id,
            access_token=ad_account.access_token,
        )
        return {"status": "success", **result}
    except Exception as e:
        log.error(f"[EDITABLE] Failed to fetch campaign tree: {e}", exc_info=True)
        raise HTTPException(status_code=502, detail=f"Failed to fetch campaign data from Meta: {str(e)}")


# ---------------------------------------------------------------------------
# POST /api/swap-creative
# ---------------------------------------------------------------------------

@router.post("/swap-creative", tags=["Campaign Edit"])
async def swap_creative_endpoint(
    request: SwapCreativeRequest,
    db:      AsyncSession = Depends(get_async_db),
):
    """
    Dedicated creative swap: create a new creative with updated copy/visuals and swap it onto an existing ad.
    Meta creatives are immutable — this is the only way to change ad copy/images on a running ad.
    """
    ad_account = await db.execute(
        select(MetaAdAccount).where(
            MetaAdAccount.fb_account_id == request.ad_account_id,
            MetaAdAccount.user_id == request.user_id,
        )
    )
    ad_account = ad_account.scalar_one_or_none()
    if not ad_account:
        raise HTTPException(status_code=404, detail="Ad account not found or access denied.")

    # Policy check
    if request.ad_copy:
        policy_payload = {
            "campaign_name": "edited campaign",
            "objective": request.objective,
            "daily_budget": 1000,
            "targeting": {"age_min": 18, "age_max": 65},
            "ad_copy": request.ad_copy,
            "creative": request.creative,
        }
        policy_result = evaluate_ad_policy(policy_payload)
        if policy_result["status"] == "REJECTED":
            first_error = next(
                (v["message"] for v in policy_result["violations"] if v["severity"] == "ERROR"),
                "Policy violation.",
            )
            return JSONResponse(status_code=422, content={
                "status": "rejected", "reason": first_error,
                "violations": policy_result["violations"],
            })

    # Resolve page_id
    page_id = request.page_id or ""
    if not page_id:
        try:
            meta = MetaAdsService()
            pages = await meta.get_facebook_pages(ad_account.access_token)
            if pages:
                page_id = pages[0].get("id", "")
        except Exception:
            pass

    meta = MetaAdsService()
    swap_service = CreativeSwapService(meta)
    result = await swap_service.swap_creative(
        ad_account_id=request.ad_account_id,
        access_token=ad_account.access_token,
        ad_fb_id=request.ad_id,
        ad_copy=request.ad_copy,
        creative_params=request.creative,
        page_id=page_id,
        objective=request.objective,
    )

    if result["status"] == "success":
        return JSONResponse(status_code=200, content=result)
    return JSONResponse(status_code=502, content=result)


# ---------------------------------------------------------------------------
# GET /api/campaign/{campaign_fb_id}/edit-history
# ---------------------------------------------------------------------------

@router.get("/campaign/{campaign_fb_id}/edit-history", tags=["Campaign Edit"])
async def get_edit_history_endpoint(
    campaign_fb_id: str,
    user_id: int,
    limit: int = 50,
    db: AsyncSession = Depends(get_async_db),
):
    """Fetch the edit audit trail for a campaign."""
    history = await get_edit_history(db, user_id, campaign_fb_id, limit)
    return {"status": "success", "history": history, "count": len(history)}


# ---------------------------------------------------------------------------
# POST /api/generate-campaign (unchanged)
# ---------------------------------------------------------------------------

@router.post("/generate-campaign", tags=["Campaign Creation"])
async def generate_campaign_endpoint(
    request: GenerateCampaignRequest,
    db: AsyncSession = Depends(get_async_db),
):
    """
    Ask the AI agent to generate a complete campaign brief.

    Supply either:
      - product_url: Agent will scrape the URL and build the campaign from product data
      - business_goal: Agent will generate from the text description

    Optionally provide ad_account_id to auto-detect currency and location from Meta.
    Returns the generated campaign parameters for sidebar preview before publishing.
    The user can edit any field and then call POST /api/create-campaign to publish.
    """
    if not request.product_url and not request.business_goal:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Either 'product_url' or 'business_goal' must be provided.",
        )
        
    # Metering
    from services.plan_service import reserve_credits_async, commit_credits_async, refund_credits_async
    try:
        from db.session import AsyncSessionLocal
        async with AsyncSessionLocal() as db:
            log_entry = await reserve_credits_async(db, request.user_id, "campaign_generation")
            log_id = log_entry.id
    except HTTPException:
        raise
        
    # Enrich with Meta Ad Account details
    currency = "USD"
    currency_symbol = "$"
    currency_subunit = 100
    location = request.location or "US"

    if request.ad_account_id and request.access_token:
        try:
            meta = MetaAdsService()
            acct_details = await meta.get_account_details(
                ad_account_id=request.ad_account_id,
                access_token=request.access_token,
            )
            if acct_details.get("currency"):
                currency = acct_details["currency"]
                currency_symbol, currency_subunit = _currency_meta(currency)
            if not request.location and acct_details.get("timezone_name"):
                location = _timezone_to_country(acct_details["timezone_name"]) or "US"
        except Exception as e:
            log.warning(f"[GENERATE] Meta API enrichment failed, using defaults: {e}")

    try:
        final_adset_count = request.adset_count if request.adset_count is not None else request.num_ad_sets
        final_ads_per_set = request.ads_per_set if request.ads_per_set is not None else request.num_ads_per_ad_set

        gen_kwargs = dict(
            audience=request.target_audience,
            budget=request.total_overall_budget,
            location=location,
            creative_preference=request.creative_preference,
            objective=request.objective,
            custom_instructions=request.custom_instructions,
            adset_count=final_adset_count,
            ads_per_set=final_ads_per_set,
            currency=currency,
            currency_symbol=currency_symbol,
            currency_subunit=currency_subunit,
        )
        # Fetch Brand Profile if provided
        brand_profile_data = None
        if request.brand_profile_id:
            import uuid
            log.info(f"[GENERATE] Attempting to fetch BrandProfile {request.brand_profile_id} for user {request.user_id}")
            try:
                profile_uuid = uuid.UUID(str(request.brand_profile_id))
                res = await db.execute(select(BrandProfile).where(BrandProfile.id == profile_uuid, BrandProfile.user_id == request.user_id))
                bp = res.scalar_one_or_none()
                if bp:
                    brand_profile_data = {
                        "name": bp.name,
                        "adjectives": bp.adjectives,
                        "market_positioning": bp.market_positioning,
                        "primary_font": bp.primary_font,
                        "colors": bp.colors
                    }
                    log.info(f"[GENERATE] Successfully injected Brand DNA for ID {request.brand_profile_id}")
                else:
                    log.warning(f"[GENERATE] BrandProfile {request.brand_profile_id} NOT FOUND for user {request.user_id}")
            except Exception as e:
                log.warning(f"[GENERATE] Failed to fetch Brand Profile: {e}")
        if request.product_url:
            generated = await generate_campaign_from_url(
                product_url=request.product_url,
                audience=request.target_audience,
                total_budget=request.total_overall_budget,
                currency_code=request.currency_code,
                location=request.location,
                state=request.state,
                district=request.district,
                city=request.city,
                pincode=request.pincode,
                custom_locations=request.custom_locations,
                creative_preference=request.creative_preference,
                objective=request.objective,
                custom_instructions=request.custom_instructions,
                adset_count=final_adset_count,
                ads_per_set=final_ads_per_set,
                brand_profile=brand_profile_data,
                product_image_b64=request.product_image_b64,
                duration_days=request.duration_days,
            )
        else:
            generated = await generate_campaign_from_goal(
                business_goal=request.business_goal,
                audience=request.target_audience,
                total_budget=request.total_overall_budget,
                currency_code=request.currency_code,
                location=request.location,
                state=request.state,
                district=request.district,
                city=request.city,
                pincode=request.pincode,
                custom_locations=request.custom_locations,
                creative_preference=request.creative_preference,
                objective=request.objective,
                custom_instructions=request.custom_instructions,
                adset_count=final_adset_count,
                ads_per_set=final_ads_per_set,
                brand_profile=brand_profile_data,
                product_image_b64=request.product_image_b64,
                duration_days=request.duration_days,
            )
        return {
            "status":    "success",
            "currency":  currency,
            "currency_symbol": currency_symbol,
            "location":  location,
            "generated": generated,
        }
    except Exception as e:
        from db.session import AsyncSessionLocal
        async with AsyncSessionLocal() as db:
            await refund_credits_async(db, log_id, error_message=str(e))
        log.error(f"[GENERATE] Campaign generation failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"AI campaign generation failed: {str(e)}",
        )
    finally:
        if "generated" in locals():
            from db.session import AsyncSessionLocal
            async with AsyncSessionLocal() as db:
                await commit_credits_async(db, log_id)


# ---------------------------------------------------------------------------
# Helpers — timezone → country, currency metadata
# ---------------------------------------------------------------------------

_TIMEZONE_COUNTRY_MAP: Dict[str, str] = {
    "Asia/Kolkata": "IN", "Asia/Calcutta": "IN",
    "Asia/Colombo": "LK", "Asia/Dhaka": "BD", "Asia/Kathmandu": "NP",
    "Asia/Karachi": "PK", "Asia/Kabul": "AF",
    "Asia/Dubai": "AE", "Asia/Riyadh": "SA", "Asia/Kuwait": "KW",
    "Asia/Singapore": "SG", "Asia/Kuala_Lumpur": "MY",
    "Asia/Bangkok": "TH", "Asia/Jakarta": "ID",
    "Asia/Tokyo": "JP", "Asia/Seoul": "KR", "Asia/Shanghai": "CN",
    "America/New_York": "US", "America/Chicago": "US",
    "America/Denver": "US", "America/Los_Angeles": "US",
    "America/Toronto": "CA", "America/Vancouver": "CA",
    "America/Sao_Paulo": "BR", "America/Mexico_City": "MX",
    "Europe/London": "GB", "Europe/Paris": "FR",
    "Europe/Berlin": "DE", "Europe/Amsterdam": "NL",
    "Europe/Rome": "IT", "Europe/Madrid": "ES",
    "Europe/Moscow": "RU",
    "Australia/Sydney": "AU", "Australia/Melbourne": "AU",
    "Pacific/Auckland": "NZ",
    "Africa/Nairobi": "KE", "Africa/Lagos": "NG",
    "Africa/Johannesburg": "ZA", "Africa/Cairo": "EG",
}

def _timezone_to_country(timezone_name: str) -> Optional[str]:
    if not timezone_name:
        return None
    if timezone_name in _TIMEZONE_COUNTRY_MAP:
        return _TIMEZONE_COUNTRY_MAP[timezone_name]
    prefix_map = {"America": "US", "Europe": "GB", "Asia": "IN",
                  "Africa": "NG", "Australia": "AU", "Pacific": "US"}
    prefix = timezone_name.split("/")[0] if "/" in timezone_name else ""
    return prefix_map.get(prefix)

_ZERO_DECIMAL = {"JPY", "KRW", "VND", "IDR", "CLP", "ISK", "PYG", "UGX"}
_CURRENCY_SYMBOLS = {
    "USD": "$", "EUR": "€", "GBP": "£", "INR": "₹", "AUD": "A$", "CAD": "CA$",
    "SGD": "S$", "AED": "د.إ", "SAR": "﷼", "BRL": "R$", "MXN": "MX$", "JPY": "¥",
    "KRW": "₩", "CNY": "¥", "THB": "฿", "ZAR": "R", "NGN": "₦", "KES": "KSh",
    "PKR": "₨", "BDT": "৳", "LKR": "Rs",
}

def _currency_meta(currency: str):
    symbol = _CURRENCY_SYMBOLS.get(currency, currency)
    multiplier = 1 if currency in _ZERO_DECIMAL else 100
    return symbol, multiplier


# ---------------------------------------------------------------------------
# POST /api/regenerate-creative (unchanged)
# ---------------------------------------------------------------------------

@router.post("/regenerate-creative", tags=["Campaign Creation"])
async def regenerate_creative_endpoint(
    request: RegenerateCreativeRequest,
    db:      AsyncSession = Depends(get_async_db),
):
    """Regenerate an ad creative image using Azure Flux and upload to Meta."""
    from services.meta.image_generation import generate_flux_image
    from services.meta.campaign_publisher import _get_ad_account

    ad_account = await _get_ad_account(db, request.user_id, request.ad_account_id)
    if not ad_account:
        raise HTTPException(status_code=404, detail=f"Ad account '{request.ad_account_id}' not found.")
        
    from services.plan_service import reserve_credits_async, commit_credits_async, refund_credits_async
    try:
        log_entry = await reserve_credits_async(db, request.user_id, "image_generation_premium")
        log_id = log_entry.id
    except HTTPException:
        raise

    image_bytes = await generate_flux_image(request.prompt)
    if not image_bytes:
        raise HTTPException(status_code=502, detail="Failed to generate image via Azure Flux model.")

    meta = MetaAdsService()
    try:
        upload_result = await meta.upload_image(
            ad_account_id=request.ad_account_id,
            access_token=ad_account.access_token,
            image_bytes=image_bytes,
            filename=f"regenerated_{datetime.now().strftime('%Y%m%d%H%M%S')}.png",
        )
        return {"status": "success", "image_hash": upload_result.get("image_hash"), "image_url": upload_result.get("image_url")}
    except Exception as e:
        await refund_credits_async(db, log_id, error_message=str(e))
        raise HTTPException(status_code=502, detail=f"Failed to upload image to Meta: {str(e)}")
    finally:
        if "upload_result" in locals():
            await commit_credits_async(db, log_id)


# ---------------------------------------------------------------------------
# POST /api/regenerate-ad-image-prompt (unchanged)
# ---------------------------------------------------------------------------

@router.post("/regenerate-ad-image-prompt", tags=["Campaign Creation"])
async def regenerate_ad_image_prompt_endpoint(
    request: RegenerateAdImagePromptRequest,
):
    """Regenerate the structured JSON image_prompt for a single ad."""
    try:
        new_prompt = await regenerate_ad_image_prompt(
            product_title=request.product_title,
            ad_copy_text=request.ad_copy_text,
            hook=request.hook,
            copy_angle=request.copy_angle,
            pain_point=request.pain_point,
            custom_instructions=request.custom_instructions,
        )
        return {"status": "success", "image_prompt": new_prompt}
    except Exception as e:
        log.error(f"[REGEN] Image prompt regeneration failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Image prompt regeneration failed: {str(e)}")
