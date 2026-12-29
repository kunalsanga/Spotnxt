# api/routes/campaign_creation.py
"""
Campaign Creation API Routes

POST /api/upload-image    — Upload image to Meta, get image_hash
POST /api/create-campaign — Validate + Policy Check + nested Multi-Variant Meta publish
"""

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, HttpUrl
from sqlalchemy.ext.asyncio import AsyncSession

from db.session import get_async_db
from models.meta.ad_accounts import MetaAdAccount
from models.meta.campaign_creation import ImageUploadRegistry, PublishSource
from services.meta.meta_api import MetaAdsService
from services.meta.campaign_publisher import publish_campaign
from services.auth import get_current_user
from sqlalchemy import select

log = logging.getLogger("api.campaign_creation")
router = APIRouter()

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
ALLOWED_MIME_TYPES = {"image/jpeg", "image/png", "image/gif"}
MAX_FILE_SIZE_BYTES = 30 * 1024 * 1024  # 30 MB (Meta's limit)


# ---------------------------------------------------------------------------
# Pydantic schemas — Multi-Variant Structure
# ---------------------------------------------------------------------------

class TargetingSchema(BaseModel):
    model_config = {"extra": "allow"}
    age_min:            int = Field(18, ge=18, le=65)
    age_max:            int = Field(65, ge=18, le=65)
    locations:          List[Dict[str, Any]] = Field(default_factory=list)
    geo_locations:      Optional[Dict[str, Any]] = None
    interests:          List[Dict[str, Any]] = Field(default_factory=list)
    # For Warm/Hot funnel ad sets — Meta Custom Audience ID
    custom_audience_id: Optional[str] = None
    custom_audiences:   Optional[List[Dict[str, Any]]] = None
    excluded_custom_audiences: Optional[List[Dict[str, Any]]] = None

class FrequencyControlSpecSchema(BaseModel):
    model_config = {"extra": "allow"}
    event: str = Field(..., description="E.g., IMPRESSIONS")
    interval_days: int = Field(..., ge=1)
    max_frequency: int = Field(..., ge=1)

class AdCopySchema(BaseModel):
    model_config = {"extra": "allow"}
    primary_text: str = Field(..., max_length=2000)
    headline:     str = Field(..., max_length=255)
    description:  str = Field("", max_length=255)

class CreativeSchema(BaseModel):
    model_config = {"extra": "allow"}
    image_hash:      str = ""            # empty = no image uploaded yet
    image_url:       str = ""            # URL for video thumbnail
    video_id:        str = ""            # empty = no video uploaded yet
    call_to_action:  str = "LEARN_MORE"
    destination_url: str = ""
    # Lead Gen Fields
    lead_destination: Optional[str] = None
    lead_gen_form_id: Optional[str] = None
    # WhatsApp Chat Builder
    whatsapp_template_id: Optional[int] = None

class AdSchema(BaseModel):
    """A single ad variation inside an Ad Set."""
    model_config = {"extra": "allow"}
    ad_name:     str = "Ad Variation"
    ad_type:     str = "IMAGE"          # IMAGE | CAROUSEL | VIDEO
    copy_angle:  Optional[str] = None   # Emotional | Feature-led | Urgency | etc.
    ad_copy:     AdCopySchema
    creative:    CreativeSchema

class AdSetSchema(BaseModel):
    """A single targeting strategy that can contain multiple ad variations."""
    model_config = {"extra": "allow"}
    adset_name:           str = Field(..., min_length=1, max_length=400)
    strategy_label:       Optional[str] = None   # e.g. "Broad Reach", "High Intent"
    funnel_stage:         Optional[str] = None   # "COLD" | "WARM" | "HOT"
    daily_budget:         Optional[int] = Field(None, ge=1, description="Daily budget in smallest currency unit (cents)")
    total_overall_budget: Optional[int] = Field(None, ge=1, description="Total budget for this ad set")
    targeting:            TargetingSchema = Field(default_factory=TargetingSchema)
    frequency_control_specs: Optional[List[FrequencyControlSpecSchema]] = None
    destination_type:     Optional[str] = None
    ads:            List[AdSchema] = Field(default_factory=list)

class AiRecommendationSchema(BaseModel):
    model_config = {"extra": "allow"}
    best_adset_index: int = 0
    reason:           str = ""


class CreateCampaignRequest(BaseModel):
    user_id:            int
    ad_account_id:      str          # the fb_account_id e.g. "act_123..."
    campaign_name:      str = Field(..., min_length=1, max_length=400)
    objective:          str
    special_ad_categories: List[str] = Field(default_factory=list)
    page_id:            Optional[str] = None
    # Required for OUTCOME_SALES campaigns — Meta Pixel ID from Events Manager
    pixel_id:           Optional[str] = None
    # Required for OUTCOME_APP_PROMOTION campaigns — your app's Meta App ID
    application_id:     Optional[str] = None
    # Object store URL for App Promotion (optional but improves results)
    object_store_url:   Optional[str] = None
    source:             Optional[str] = "MANUAL"   # MANUAL | AI_GENERATED | AUDIT_EDIT
    ai_recommendation:  Optional[AiRecommendationSchema] = None

    # --- Redistribution Constraints ---
    total_overall_budget: Optional[float] = Field(None, description="Enforced total budget. If provided, ad set budgets will be scaled to match this.")
    duration_days:        Optional[int] = Field(None, description="Campaign duration in days. Required if total_overall_budget is used.")

    # --- Multi-variant nested structure ---
    ad_sets:            List[AdSetSchema] = Field(
        ...,
        min_length=1,
        description="One or more Ad Set strategies, each with 1+ ad variations.",
    )


# ---------------------------------------------------------------------------
# POST /api/upload-image
# ---------------------------------------------------------------------------

@router.post("/upload-image", tags=["Campaign Creation"])
async def upload_image(
    file:          UploadFile = File(...),
    user_id:       int        = Form(...),
    ad_account_id: str        = Form(...),
    db:            AsyncSession = Depends(get_async_db),
):
    """
    Accept an image from the frontend, upload it to the Meta Ad Account media
    library, and return the image_hash required for building Ad Creatives.

    Returns:
        { "status": "success", "image_hash": "abc123", "image_url": "https://..." }
    """
    # --- 1. Validate file type ---
    content_type = file.content_type or ""
    if content_type not in ALLOWED_MIME_TYPES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unsupported file type '{content_type}'. Allowed: {ALLOWED_MIME_TYPES}",
        )

    # --- 2. Read bytes and validate size ---
    image_bytes = await file.read()
    if len(image_bytes) > MAX_FILE_SIZE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File size {len(image_bytes)} exceeds the 30 MB Meta limit.",
        )

    # --- 3. Verify user owns this ad account ---
    result = await db.execute(
        select(MetaAdAccount).where(
            MetaAdAccount.fb_account_id == ad_account_id,
            MetaAdAccount.user_id == user_id,
        )
    )
    ad_account = result.scalar_one_or_none()
    if not ad_account:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Ad account '{ad_account_id}' not found or access denied for user {user_id}.",
        )

    # --- 4. Upload to Meta ---
    try:
        meta = MetaAdsService()
        upload_result = await meta.upload_image(
            ad_account_id=ad_account_id,
            access_token=ad_account.access_token,
            image_bytes=image_bytes,
            filename=file.filename or "upload.jpg",
        )
    except Exception as e:
        log.error(f"[UPLOAD] Meta image upload failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Meta image upload failed: {str(e)}",
        )

    image_hash = upload_result.get("image_hash")
    image_url  = upload_result.get("image_url")

    if not image_hash:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Meta returned no image_hash. Upload may have failed.",
        )

    # --- 5. Store in registry ---
    registry_entry = ImageUploadRegistry(
        user_id=user_id,
        ad_account_id=ad_account.id,
        image_hash=image_hash,
        image_url=image_url,
        original_filename=file.filename,
        file_size_bytes=len(image_bytes),
        mime_type=content_type,
    )
    db.add(registry_entry)
    await db.commit()

    log.info(f"[UPLOAD] ✅ image_hash={image_hash} user={user_id} account={ad_account_id}")
    return {"status": "success", "image_hash": image_hash, "image_url": image_url}


# ---------------------------------------------------------------------------
# POST /api/create-campaign
# ---------------------------------------------------------------------------

@router.post("/create-campaign", tags=["Campaign Creation"])
async def create_campaign(
    request: CreateCampaignRequest,
    db:      AsyncSession = Depends(get_async_db),
):
    """
    Validate, policy-check, and publish a multi-variant campaign via the
    nested Meta API flow (1 Campaign → N Ad Sets → M Ads each).

    Returns:
        Success: { "status": "success", "campaign_id": "...", "ad_sets": [...] }
        Rejection: { "status": "rejected", "reason": "...", "violations": [...] }
        Error: { "status": "error", "stage": "...", "meta_error": "..." }
    """
    user_id = request.user_id

    # ------------------------------------------------------------------
    # Pre-flight validation — return friendly HTTP 422 BEFORE hitting Meta
    # ------------------------------------------------------------------
    objective = request.objective.upper().strip()

    # Normalize short-form objectives that the AI generator may produce.
    # E.g. "SALES" → "OUTCOME_SALES", "LEADS" → "OUTCOME_LEADS"
    _OBJECTIVE_ALIASES = {
        "SALES":        "OUTCOME_SALES",
        "LEADS":        "OUTCOME_LEADS",
        "TRAFFIC":      "OUTCOME_TRAFFIC",
        "AWARENESS":    "OUTCOME_AWARENESS",
        "ENGAGEMENT":   "OUTCOME_ENGAGEMENT",
        "APP_PROMOTION":"OUTCOME_APP_PROMOTION",
    }
    objective = _OBJECTIVE_ALIASES.get(objective, objective)
    # Ensure it always starts with OUTCOME_ to match Meta's API requirement
    if not objective.startswith("OUTCOME_"):
        log.warning(
            f"[CREATE_CAMPAIGN] Unrecognised objective '{objective}' — defaulting to OUTCOME_TRAFFIC"
        )
        objective = "OUTCOME_TRAFFIC"

    if objective == "OUTCOME_SALES" and not (request.pixel_id or "").strip():
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={
                "status": "error",
                "stage":  "pre_flight_validation",
                "code":   "pixel_id_required",
                "message": (
                    "OUTCOME_SALES campaigns require a Meta Pixel ID. "
                    "Please provide 'pixel_id' (found in Meta Events Manager → Pixels). "
                    "If you are targeting an Amazon or affiliate link, use OUTCOME_TRAFFIC instead."
                ),
            },
        )

    if objective == "OUTCOME_APP_PROMOTION" and not (request.application_id or "").strip():
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={
                "status": "error",
                "stage":  "pre_flight_validation",
                "code":   "application_id_required",
                "message": (
                    "OUTCOME_APP_PROMOTION campaigns require a Meta App ID. "
                    "Please provide 'application_id' (found in Meta for Developers → My Apps)."
                ),
            },
        )

    # Build a flat campaign-level payload for the publisher
    payload = {
        "ad_account_id":        request.ad_account_id,
        "campaign_name":        request.campaign_name,
        "objective":            objective,
        "special_ad_categories": request.special_ad_categories or [],
        "page_id":              request.page_id or "",
        "pixel_id":             request.pixel_id or "",
        "application_id":       request.application_id or "",
        "object_store_url":     request.object_store_url or "",
        "ai_recommendation":    request.ai_recommendation.model_dump() if request.ai_recommendation else None,
        "total_overall_budget": request.total_overall_budget,
        "duration_days":        request.duration_days,
        # Nested variant structure
        "ad_sets": [
            {
                "adset_name":     ad_set.adset_name,
                "strategy_label": ad_set.strategy_label,
                "funnel_stage":   ad_set.funnel_stage or "COLD",
                "daily_budget":   ad_set.daily_budget,
                "destination_type": ad_set.destination_type,
                "targeting":      ad_set.targeting.model_dump(),
                "frequency_control_specs": [f.model_dump() for f in ad_set.frequency_control_specs] if ad_set.frequency_control_specs else None,
                "ads": [
                    {
                        "ad_name":    ad.ad_name,
                        "ad_type":    ad.ad_type,
                        "copy_angle": ad.copy_angle,
                        "ad_copy":    ad.ad_copy.model_dump(),
                        "creative":   ad.creative.model_dump(),
                    }
                    for ad in ad_set.ads
                ],
            }
            for ad_set in request.ad_sets
        ],
    }

    # Map source string to enum
    source_map = {
        "AI_GENERATED": PublishSource.AI_GENERATED,
        "AUDIT_EDIT":   PublishSource.AUDIT_EDIT,
        "MANUAL":       PublishSource.MANUAL,
    }
    source = source_map.get((request.source or "MANUAL").upper(), PublishSource.MANUAL)

    result = await publish_campaign(
        payload=payload,
        db=db,
        user_id=user_id,
        source=source,
    )

    # Map publisher result to HTTP status codes
    if result["status"] == "success":
        return JSONResponse(status_code=status.HTTP_201_CREATED, content=result)
    elif result["status"] == "rejected":
        return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content=result)
    else:
        return JSONResponse(status_code=status.HTTP_502_BAD_GATEWAY, content=result)
