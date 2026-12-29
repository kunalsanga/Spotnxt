# api/routes/campaign_edit.py
"""
Campaign Edit API Route

POST /api/edit-campaign  — Apply audit-suggested changes to an existing campaign
POST /api/generate-campaign — Ask the AI to generate a campaign from a URL or goal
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
from services.meta.campaign_generator import (
    generate_campaign_from_goal,
    generate_campaign_from_url,
    regenerate_ad_image_prompt,
)
from services.meta.meta_api import MetaAdsService
from models.meta.ad_accounts import MetaAdAccount
from sqlalchemy import select

log = logging.getLogger("api.campaign_edit")
router = APIRouter()


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------

class EditCampaignRequest(BaseModel):
    user_id:       int
    ad_account_id: str = Field(..., description="fb_account_id e.g. 'act_123456' or '123456'")

    # Target entity IDs — at least one must be provided
    campaign_id:   Optional[str] = None
    adset_id:      Optional[str] = None
    ad_id:         Optional[str] = None

    # Loose-typed changes dict; validated per-entity in the publisher
    changes:       Dict[str, Any] = Field(
        ...,
        description=(
            "Fields to update. Campaign fields: name, status, objective. "
            "Ad set fields: daily_budget, targeting, billing_event, optimization_goal. "
            "Ad fields: name, status."
        ),
        examples=[{"daily_budget": 5000, "ad_copy": {"headline": "New Headline"}}],
    )
    # Optional context for re-policy-checking
    campaign_name: Optional[str] = None
    objective:     Optional[str] = None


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
    city:                Optional[str] = Field(None, description="City name")
    creative_preference: str = Field("image ad", description="E.g. 'image ad', 'video ad', 'carousel'")
    objective:           Optional[str] = Field(None, description="Preferred Meta Ads objective, e.g. 'SALES', 'LEADS', 'AWARENESS', 'TRAFFIC'")
    custom_instructions: Optional[str] = Field(None, description="Specific instructions for the AI on focus, creatives, angles, etc.")
    adset_count:         Optional[int] = Field(None, description="Explicit number of ad sets to generate. If None, AI decides.")
    ads_per_set:         Optional[int] = Field(None, description="Explicit number of ads per ad set to generate. If None, AI decides.")
    num_ad_sets:         Optional[int] = Field(None, description="Alias for adset_count")
    num_ads_per_ad_set:  Optional[int] = Field(None, description="Alias for ads_per_set")


class RegenerateAdImagePromptRequest(BaseModel):
    product_title:       str = Field(..., description="Product or business name")
    ad_copy_text:        str = Field(..., description="The ad's primary text / copy")
    hook:                str = Field("", description="The ad's hook line")
    copy_angle:          str = Field("", description="The ad's copy angle, e.g. 'Primary Pain'")
    pain_point:          str = Field("", description="The pain point this ad targets")
    custom_instructions: Optional[str] = Field(None, description="Any custom instructions (e.g. language, branding)")



class RegenerateCreativeRequest(BaseModel):
    user_id:       int
    ad_account_id: str = Field(..., description="fb_account_id e.g. 'act_123456' or '123456'")
    prompt:        str = Field(..., description="AI image generation prompt")


# ---------------------------------------------------------------------------
# POST /api/edit-campaign
# ---------------------------------------------------------------------------

@router.post("/edit-campaign", tags=["Campaign Edit"])
async def edit_campaign_endpoint(
    request: EditCampaignRequest,
    db:      AsyncSession = Depends(get_async_db),
):
    """
    Apply audit-suggested (or user-initiated) changes to an existing Meta campaign,
    ad set, or ad. Re-validates policy if ad copy is being changed.

    Returns:
        { "status": "success", "updated": { "campaign": bool, "adset": bool, "ad": bool } }
        { "status": "rejected", "reason": "...", "violations": [...] }
        { "status": "error", "stage": "...", "meta_error": "..." }
    """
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
# POST /api/generate-campaign
# ---------------------------------------------------------------------------

@router.post("/generate-campaign", tags=["Campaign Creation"])
async def generate_campaign_endpoint(
    request: GenerateCampaignRequest,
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

    # ------------------------------------------------------------------
    # Enrich with Meta Ad Account details (currency + location)
    # ------------------------------------------------------------------
    currency = "USD"          # default
    currency_symbol = "$"     # default
    currency_subunit = 100    # cents per dollar
    location = request.location or "US"  # fallback if no account given

    if request.ad_account_id and request.access_token:
        # Call Meta Graph API directly — no DB lookup needed
        try:
            meta = MetaAdsService()
            acct_details = await meta.get_account_details(
                ad_account_id=request.ad_account_id,
                access_token=request.access_token,
            )
            # Use Meta-reported currency
            if acct_details.get("currency"):
                currency = acct_details["currency"]
                currency_symbol, currency_subunit = _currency_meta(currency)

            # Auto-derive country code from timezone if location not given
            if not request.location and acct_details.get("timezone_name"):
                location = _timezone_to_country(acct_details["timezone_name"]) or "US"
                log.info(f"[GENERATE] Auto-detected location: {location} (from tz={acct_details['timezone_name']})")

            log.info(
                f"[GENERATE] Account currency: {currency} ({currency_symbol}), "
                f"location: {location}, subunit: {currency_subunit}"
            )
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
                creative_preference=request.creative_preference,
                objective=request.objective,
                custom_instructions=request.custom_instructions,
                adset_count=final_adset_count,
                ads_per_set=final_ads_per_set,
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
                creative_preference=request.creative_preference,
                objective=request.objective,
                custom_instructions=request.custom_instructions,
                adset_count=final_adset_count,
                ads_per_set=final_ads_per_set,
            )
        return {
            "status":    "success",
            "currency":  currency,
            "currency_symbol": currency_symbol,
            "location":  location,
            "generated": generated,
        }
    except Exception as e:
        log.error(f"[GENERATE] Campaign generation failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"AI campaign generation failed: {str(e)}",
        )


# ---------------------------------------------------------------------------
# Helpers — timezone → country, currency metadata
# ---------------------------------------------------------------------------

# A representative mapping of common IANA timezone prefixes → ISO 2-letter country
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
    """Return a 2-letter ISO country code from an IANA timezone string."""
    if not timezone_name:
        return None
    # Exact match first
    if timezone_name in _TIMEZONE_COUNTRY_MAP:
        return _TIMEZONE_COUNTRY_MAP[timezone_name]
    # Prefix match (e.g. "America/..." → US as fallback)
    prefix_map = {"America": "US", "Europe": "GB", "Asia": "IN",
                  "Africa": "NG", "Australia": "AU", "Pacific": "US"}
    prefix = timezone_name.split("/")[0] if "/" in timezone_name else ""
    return prefix_map.get(prefix)


# Currencies where the smallest subunit ≠ 1/100
# Most currencies: 1 major = 100 subunits (cents/paise/etc.)
# Zero-decimal: JPY, KRW, etc. — 1 unit = 1 subunit
_ZERO_DECIMAL = {"JPY", "KRW", "VND", "IDR", "CLP", "ISK", "PYG", "UGX"}
_CURRENCY_SYMBOLS = {
    "USD": "$", "EUR": "€", "GBP": "£",
    "INR": "₹", "AUD": "A$", "CAD": "CA$",
    "SGD": "S$", "AED": "د.إ", "SAR": "﷼",
    "BRL": "R$", "MXN": "MX$", "JPY": "¥",
    "KRW": "₩", "CNY": "¥", "THB": "฿",
    "ZAR": "R", "NGN": "₦", "KES": "KSh",
    "PKR": "₨", "BDT": "৳", "LKR": "Rs",
}

def _currency_meta(currency: str):
    """Return (symbol, subunit_multiplier) for a given ISO currency code."""
    symbol = _CURRENCY_SYMBOLS.get(currency, currency)
    multiplier = 1 if currency in _ZERO_DECIMAL else 100
    return symbol, multiplier


# ---------------------------------------------------------------------------
# POST /api/regenerate-creative
# ---------------------------------------------------------------------------

@router.post("/regenerate-creative", tags=["Campaign Creation"])
async def regenerate_creative_endpoint(
    request: RegenerateCreativeRequest,
    db:      AsyncSession = Depends(get_async_db),
):
    """
    Regenerate an ad creative image using the Azure Flux model and upload it to Meta.
    Returns the Meta image_hash and preview URL.
    """
    from services.meta.image_generation import generate_flux_image
    from services.meta.meta_api import MetaAdsService
    from services.meta.campaign_publisher import _get_ad_account

    # 1. Fetch ad account to get access token
    ad_account = await _get_ad_account(db, request.user_id, request.ad_account_id)
    if not ad_account:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Ad account '{request.ad_account_id}' not found or access denied.",
        )

    # 2. Generate image bytes from Flux
    image_bytes = await generate_flux_image(request.prompt)
    if not image_bytes:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to generate image via Azure Flux model.",
        )

    # 3. Upload to Meta
    meta = MetaAdsService()
    try:
        upload_result = await meta.upload_image(
            ad_account_id=request.ad_account_id,
            access_token=ad_account.access_token,
            image_bytes=image_bytes,
            filename=f"regenerated_{datetime.now().strftime('%Y%m%d%H%M%S')}.png",
        )
        return {
            "status":     "success",
            "image_hash": upload_result.get("image_hash"),
            "image_url":  upload_result.get("image_url"),
        }
    except Exception as e:
        log.error(f"[REGENERATE] Meta image upload failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to upload regenerated image to Meta: {str(e)}",
        )


# ---------------------------------------------------------------------------
# POST /api/regenerate-ad-image-prompt
# ---------------------------------------------------------------------------

@router.post("/regenerate-ad-image-prompt", tags=["Campaign Creation"])
async def regenerate_ad_image_prompt_endpoint(
    request: RegenerateAdImagePromptRequest,
):
    """
    Regenerate the structured JSON image_prompt for a single ad.
    The frontend sends the ad's context (copy, hook, angle) and gets back
    a fresh image_prompt object with visual_dna, environment, composition, etc.
    """
    try:
        new_prompt = await regenerate_ad_image_prompt(
            product_title=request.product_title,
            ad_copy_text=request.ad_copy_text,
            hook=request.hook,
            copy_angle=request.copy_angle,
            pain_point=request.pain_point,
            custom_instructions=request.custom_instructions,
        )
        return {
            "status": "success",
            "image_prompt": new_prompt,
        }
    except Exception as e:
        log.error(f"[REGEN] Image prompt regeneration failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Image prompt regeneration failed: {str(e)}",
        )
