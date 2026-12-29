# api/routes/meta/images.py
"""
AI Image Generation API Routes

POST /api/images/generate       — Generate ad image via FLUX.2 + upload to Meta
"""
import base64
import logging
from typing import Optional, Union, Dict

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db.session import get_async_db
from models.meta.ad_accounts import MetaAdAccount
from services.meta.image_generator import generate_gemini_image_b64
from services.meta.meta_api import MetaAdsService

log = logging.getLogger("api.images")
router = APIRouter()


# ---------------------------------------------------------------------------
# Pydantic Schemas
# ---------------------------------------------------------------------------

class GenerateImageRequest(BaseModel):
    user_id:       int
    ad_account_id: str = Field(..., description="Meta ad account id, e.g. act_123")
    image_prompt:  Union[str, dict] = Field(..., description="The AI image prompt string or JSON dict from campaign generator")
    width:         int = Field(1024, ge=256, le=2048)
    height:        int = Field(1024, ge=256, le=2048)


class GenerateImageResponse(BaseModel):
    status:      str
    image_hash:  Optional[str] = None
    image_url:   Optional[str] = None
    preview_b64: Optional[str] = None
    message:     Optional[str] = None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _get_ad_account(db: AsyncSession, user_id: int, fb_account_id: str):
    """Fetch ad account — loads only required columns to avoid missing-column errors."""
    result = await db.execute(
        select(
            MetaAdAccount.id,
            MetaAdAccount.fb_account_id,
            MetaAdAccount.access_token,
        ).where(
            MetaAdAccount.fb_account_id == fb_account_id
        )
    )
    acc = result.first()
    if not acc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Ad account '{fb_account_id}' not found or access denied for user {user_id}.",
        )
    return acc


# ---------------------------------------------------------------------------
# POST /api/images/generate — Generate AI image + upload to Meta
# ---------------------------------------------------------------------------

@router.post(
    "/images/generate",
    response_model=GenerateImageResponse,
    summary="Generate an ad image via FLUX.2 and upload to Meta",
)
async def generate_ad_image(
    request: GenerateImageRequest,
    db:      AsyncSession = Depends(get_async_db),
):
    """
    1. Calls FLUX.2-pro to generate an image from the provided `image_prompt`.
    2. Decodes the base64 image into bytes.
    3. Uploads the image bytes to the Meta Ad Account's media library.
    4. Returns the `image_hash` (needed for ad creative) and a preview URL.

    The frontend can call this endpoint for each ad in parallel to populate
    images while the user reviews the campaign strategy.
    """
    log.info(f"[IMAGE] Generate request for user {request.user_id}, account {request.ad_account_id}")

    # --- Validate ad account & get access token ---
    account = await _get_ad_account(db, request.user_id, request.ad_account_id)

    if not account.access_token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No Meta access token found for this ad account. Please reconnect your Meta account.",
        )

    # --- Step 1: Generate image via FLUX.2 ---
    if isinstance(request.image_prompt, dict):
        if "visual_dna" in request.image_prompt:
            # New heavily structured JSON format
            p = request.image_prompt
            prompt_str = (
                f"Premium, high-end graphic advertisement poster. "
                f"Subject: {p.get('visual_dna', {}).get('subject_description', '')}, {p.get('visual_dna', {}).get('action_or_expression', '')}. "
                f"Setting: {p.get('environment', {}).get('setting', '')}, {p.get('environment', {}).get('lighting_atmosphere', '')}. "
                f"Aesthetic: {p.get('composition', {}).get('aesthetic_style', '')}, {p.get('composition', {}).get('layout_rules', '')}. "
                f"Palette: {p.get('environment', {}).get('color_palette', '')}. "
                f"Must explicitly include the text: '{p.get('text_overlay', {}).get('primary_text', '')}' using {p.get('text_overlay', {}).get('typography_style', 'elegant font')}. "
                f"Format: {p.get('technical_specs', {}).get('aspect_ratio', '')}, {p.get('technical_specs', {}).get('resolution', '')} resolution."
            )
        else:
            # Old JSON format
            prompt_str = request.image_prompt.get("prompt", "")
    else:
        # String format
        prompt_str = request.image_prompt
    
    log.info(f"[IMAGE] Step 1: Calling FLUX.2 with prompt: '{prompt_str[:60]}...'")
    try:
        b64_image = await generate_gemini_image_b64(
            prompt=prompt_str,
            width=request.width,
            height=request.height,
        )
    except Exception as e:
        log.error(f"[IMAGE] FLUX.2 generation failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Image generation failed: {str(e)}",
        )

    if not b64_image:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="FLUX.2 returned no image data. Please try again.",
        )

    # --- Step 2: Decode base64 → bytes ---
    try:
        image_bytes = base64.b64decode(b64_image)
    except Exception as e:
        log.error(f"[IMAGE] Base64 decode failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to decode generated image.",
        )

    log.info(f"[IMAGE] Step 2: Image decoded — {len(image_bytes)} bytes")

    # --- Step 3: Upload to Meta Ad Account ---
    log.info(f"[IMAGE] Step 3: Uploading to Meta ad account {request.ad_account_id}")
    try:
        meta_service = MetaAdsService()
        upload_result = await meta_service.upload_image(
            ad_account_id=request.ad_account_id,
            access_token=account.access_token,
            image_bytes=image_bytes,
            filename="ai_generated_ad.png",
        )
    except Exception as e:
        log.error(f"[IMAGE] Meta upload failed: {e}")
        # Still return the image even if Meta upload fails
        # so the user can see what was generated
        return GenerateImageResponse(
            status="partial",
            preview_b64=b64_image[:200] + "..." if len(b64_image) > 200 else b64_image,
            message=f"Image generated but Meta upload failed: {str(e)}. You can retry the upload later.",
        )

    image_hash = upload_result.get("image_hash")
    image_url  = upload_result.get("image_url")

    log.info(f"[IMAGE] ✅ Done! hash={image_hash}, url={image_url}")

    return GenerateImageResponse(
        status="success",
        image_hash=image_hash,
        image_url=image_url,
        preview_b64=b64_image,
        message="Image generated and uploaded to Meta successfully.",
    )
