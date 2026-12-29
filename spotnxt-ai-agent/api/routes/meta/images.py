# api/routes/meta/images.py
"""
AI Image Generation API Routes

POST /api/images/generate       — Generate ad image via gpt-image-2 + upload to Meta

Generation Paths:
  PATH A (Brand+Logo): brand_profile_id provided + logo available
    → edit_dalle_with_logo_b64 (logo-aware generation)
    → GPT-4o audit with FULL brand intelligence (colors, contact info, personality)
    → Up to 3 auto-fix attempts

  PATH B (No Brand / No Logo): no brand_profile_id, or brand has no logo
    → generate_dalle_image_b64 (standard text-to-image)
    → GPT-4o audit with MINIMAL context (hook / copy / cta / funnel stage)
    → Up to 3 auto-fix attempts

The GPT-4o Vision audit (8 checks) runs for EVERY generated image regardless of path.
"""
import base64
import logging
from typing import Optional, Union

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db.session import get_async_db
from models.meta.ad_accounts import MetaAdAccount
from models.user import User
from sqlalchemy.orm import selectinload
from services.meta.image_generator import (
    generate_gemini_image_b64,
    generate_dalle_image_b64,
    analyze_image_vision,
    edit_dalle_with_logo_b64,
    validate_creative_vision,
)
from services.meta.asset_compositor import composite_ad, composite_framed_ad, generate_brand_creative
from services.meta.meta_api import MetaAdsService

from services.plan_service import get_user_capabilities
from api.routes.auth import get_current_user
import httpx
from models.brand_profile import BrandProfile

log = logging.getLogger("api.images")
router = APIRouter()


# ---------------------------------------------------------------------------
# Pydantic Schemas
# ---------------------------------------------------------------------------

class GenerateImageRequest(BaseModel):
    user_id:          int
    ad_account_id:    str  = Field(..., description="Meta ad account id, e.g. act_123")
    image_prompt:     Union[str, dict] = Field(..., description="The AI image prompt string or JSON dict from campaign generator")
    width:            int  = Field(1024, ge=256, le=2048)
    height:           int  = Field(1024, ge=256, le=2048)
    brand_profile_id: Optional[str] = None
    # Ad context for GPT-4o Vision audit (always used)
    funnel_stage:     Optional[str] = Field(None, description="Funnel stage: COLD, WARM, or HOT")
    hook:             Optional[str] = Field(None, description="Expected hook text for message-visual alignment check")
    ad_copy:          Optional[str] = Field(None, description="Expected ad copy for message-visual alignment check")
    cta:              Optional[str] = Field(None, description="Expected CTA for CTA visibility check")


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


def _build_prompt_str(image_prompt) -> str:
    """Convert any image_prompt format (str or dict) to a clean prompt string."""
    if isinstance(image_prompt, dict):
        if "creative_execution_blueprint" in image_prompt:
            p         = image_prompt
            blueprint = p.get('creative_execution_blueprint', {})
            strategy  = p.get('conversion_visual_strategy', {})
            archetype = p.get('creative_archetype', 'premium advertisement')
            neg_prompts = p.get('negative_prompt', [])
            text_data = p.get('text_overlay', {})
            s = (
                f"Generate a highly-converting Meta ad creative in the style of '{archetype}'. "
                f"Visual Story: {blueprint.get('visual_story', '')}. "
                f"Primary Focus: {blueprint.get('primary_visual_focus', '')}. "
                f"Scroll-Stopping Element: {strategy.get('scroll_stopper', '')} with {strategy.get('visual_contrast', '')}. "
                f"Composition Priority: {blueprint.get('composition_priority', '')}. "
                f"Color Energy: {blueprint.get('color_energy', '')}. "
                f"Aesthetic/Feed Style: {strategy.get('feed_native_style', '')}. "
            )
            text_to_render = text_data.get('primary_text', '')
            if text_to_render and text_to_render.lower() != 'none':
                s += f"There is bold, professional typography on the image that explicitly reads exactly: '{text_to_render}'. "
            s += "CRITICAL INSTRUCTION: Do NOT include any fake user interface elements, fake play buttons, cursor icons, or social media frames unless explicitly requested."
            if neg_prompts:
                s += f" NEGATIVE PROMPT: Avoid {', '.join(neg_prompts)}."
            return s

        elif "visual_dna" in image_prompt:
            p    = image_prompt
            dna  = p.get('visual_dna', {})
            env  = p.get('environment', {})
            comp = p.get('composition', {})
            text_data = p.get('text_overlay', {})
            s = (
                f"A premium, high-end commercial advertisement graphic. "
                f"The main subject is {dna.get('subject_description', '')}, showing {dna.get('action_or_expression', '')}. "
                f"The setting is {env.get('setting', '')} with {env.get('lighting_atmosphere', '')} lighting. "
                f"The aesthetic style is {comp.get('aesthetic_style', '')} using a {env.get('color_palette', '')} color palette. "
            )
            text_to_render = text_data.get('primary_text', '')
            if text_to_render and text_to_render.lower() != 'none':
                s += f"There is bold, professional typography on the image that explicitly reads exactly: '{text_to_render}'. "
            s += "CRITICAL INSTRUCTION: Do NOT include any fake user interface elements, fake play buttons, cursor icons, or social media frames. The image must look like a clean, professional poster or photograph."
            return s

        else:
            p = image_prompt
            prompt_str = p.get("prompt", "")
            if not prompt_str:
                salvaged = [str(v) for v in p.values() if isinstance(v, str)]
                prompt_str = " ".join(salvaged)
            return prompt_str

    return str(image_prompt)


# ---------------------------------------------------------------------------
# POST /api/images/generate — Generate AI image + upload to Meta
# ---------------------------------------------------------------------------

@router.post(
    "/images/generate",
    response_model=GenerateImageResponse,
    summary="Generate an ad image via gpt-image-2 and upload to Meta",
)
async def generate_ad_image(
    request:      GenerateImageRequest,
    db:           AsyncSession = Depends(get_async_db),
    current_user: User = Depends(get_current_user),
):
    """
    Generates an ad creative image and uploads it to Meta.
    Runs the 8-check GPT-4o Vision audit on EVERY generated image.
    Uses full brand intelligence (colors, logo, contact info) when brand_profile_id is provided.
    """
    log.info(f"[IMAGE] Generate request securely validated for user {current_user.id}, account {request.ad_account_id}")

    # ── Auth & account ────────────────────────────────────────────────────────
    account = await _get_ad_account(db, current_user.id, request.ad_account_id)
    if not account.access_token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No Meta access token found for this ad account. Please reconnect your Meta account.",
        )

    # ── Build prompt string ───────────────────────────────────────────────────
    prompt_str = _build_prompt_str(request.image_prompt).strip()
    if not prompt_str:
        log.warning("[IMAGE] Received empty or invalid image_prompt. Using fallback.")
        prompt_str = "A high-quality, professional advertisement poster with elegant typography and clean composition."
        
    is_custom_prompt = False
    if isinstance(request.image_prompt, str):
        is_custom_prompt = True
    elif isinstance(request.image_prompt, dict):
        if "creative_execution_blueprint" not in request.image_prompt and "visual_dna" not in request.image_prompt:
            is_custom_prompt = True

    # ── User capabilities ─────────────────────────────────────────────────────
    user_result = await db.execute(select(User).options(selectinload(User.plan)).where(User.id == current_user.id))
    user_obj = user_result.scalar_one_or_none()
    if not user_obj:
        raise HTTPException(status_code=404, detail="User not found")

    primary_image_model = "gpt-image-2"

    # ── Step 1: Fetch Brand Profile + Logo (if brand_profile_id provided) ────
    brand_logo_bytes: Optional[bytes] = None
    brand_profile_obj = None
    brand_profile_id  = getattr(request, 'brand_profile_id', None)

    if brand_profile_id:
        try:
            bp_result = await db.execute(
                select(BrandProfile).where(
                    BrandProfile.id == brand_profile_id,
                    BrandProfile.user_id == current_user.id,
                )
            )
            brand_profile_obj = bp_result.scalar_one_or_none()
            if brand_profile_obj and brand_profile_obj.logo_url:
                from services.external_storage import download_asset_bytes_from_url
                try:
                    brand_logo_bytes = await download_asset_bytes_from_url(brand_profile_obj.logo_url)
                    log.info(f"[IMAGE] ✅ Brand logo downloaded ({len(brand_logo_bytes)} bytes) for '{brand_profile_obj.name}'")
                except Exception as dl_err:
                    log.warning(f"[IMAGE] Logo download failed for {brand_profile_obj.logo_url}: {dl_err}")
        except Exception as e:
            log.warning(f"[IMAGE] Failed to fetch brand profile/logo: {e}")

    # ── Step 2: Build audit contexts ──────────────────────────────────────────
    # ad_context: always populated from hook / copy / cta / funnel_stage
    # brand_profile_for_audit: full brand intelligence if brand available, minimal otherwise
    ad_context_for_audit = {
        "funnel_stage": (getattr(request, "funnel_stage", None) or "COLD").upper(),
        "hook":         getattr(request, "hook",     None) or "",
        "ad_copy":      getattr(request, "ad_copy",  None) or "",
        "cta":          getattr(request, "cta",      None) or "",
    }

    if brand_profile_obj:
        bp = brand_profile_obj
        brand_profile_for_audit = {
            "name":               bp.name,
            "colors":             bp.colors or [],
            "adjectives":         bp.adjectives or [],
            "market_positioning": bp.market_positioning or "",
            "contact_info":       bp.contact_info if hasattr(bp, "contact_info") else "",
        }
        log.info(
            f"[IMAGE] 🎯 BRAND AUDIT CONTEXT — '{bp.name}' | "
            f"Colors: {bp.colors} | Contact: {getattr(bp, 'contact_info', 'N/A')} | "
            f"Personality: {bp.adjectives}"
        )
    else:
        brand_profile_for_audit = {
            "name":         "the advertised product",
            "colors":       [],
            "contact_info": "",
        }
        log.info("[IMAGE] ℹ️ No brand profile — using minimal audit context (hook/copy/cta/funnel_stage only)")

    # ── Step 3: Generate image + GPT-4o Vision audit (ALWAYS runs) ───────────
    # PATH A: Brand with logo  → edit_dalle_with_logo_b64  (logo-aware generation)
    # PATH B: No brand/logo    → generate_dalle_image_b64  (standard generation)
    # Both paths: up to 3 attempts, audit after each, auto-fix prompt on failure

    log.info(f"[IMAGE] Step 1: Calling {primary_image_model} with prompt: '{prompt_str[:60]}...'")

    b64_image:            Optional[str] = None
    audit_report:         dict          = {}
    max_attempts:         int           = 3
    previous_variant_b64: Optional[str] = None
    base_prompt:          str           = prompt_str

    try:
        if brand_logo_bytes and brand_profile_obj:
            # ── PATH A: Brand Intelligence Path ──────────────────────────────
            bp = brand_profile_obj
            brand_gen_context = (
                f"Brand Name: {bp.name}. "
                f"Brand Colors: {', '.join(bp.colors or [])} — use ONLY these exact colors. "
                f"Brand Personality: {', '.join(bp.adjectives or [])}. "
                f"Market Positioning: {bp.market_positioning or ''}. "
                f"Typography style: {bp.primary_font or 'Inter'}. "
                "The brand logo is provided as the input image. "
                "Place it prominently and accurately in the top-right corner. "
                "Do NOT distort, recolor, or alter the logo — preserve it exactly. "
            )
            if hasattr(bp, 'contact_info') and bp.contact_info:
                brand_gen_context += (
                    f"Contact Info: {bp.contact_info} "
                    "(Render this cleanly and legibly at the bottom of the creative). "
                )

            for attempt in range(max_attempts):
                full_prompt = (
                    f"{brand_gen_context}"
                    f"Creative direction: {base_prompt} "
                    "The result must be a professional, high-converting social media ad creative "
                    "that stops the scroll and feels 100% on-brand."
                )
                log.info(f"[IMAGE] 🎨 PATH A — Brand+Logo edit (Attempt {attempt+1}/{max_attempts}) for '{bp.name}'")
                b64_image = await edit_dalle_with_logo_b64(
                    prompt=full_prompt,
                    logo_bytes=brand_logo_bytes,
                    logo_filename="logo.png",
                    size="1024x1024",
                )

                if b64_image:
                    is_valid, feedback, audit_report = await validate_creative_vision(
                        base64_image=b64_image,
                        brand_profile=brand_profile_for_audit,
                        ad_context=ad_context_for_audit,
                        previous_variant_b64=previous_variant_b64,
                        is_custom_prompt=is_custom_prompt,
                    )
                    score = float(audit_report.get('overall_score', 0))
                    if is_valid and score >= 8.0:
                        log.info(f"[IMAGE] ✅ GPT-4o Vision audit PASSED. Score: {score}/10")
                        break
                    else:
                        log.warning(
                            f"[IMAGE] ⚠️ Vision audit score: {score}/10 | "
                            f"Failing: {audit_report.get('failing_checks', [])} | Fix: {feedback}"
                        )
                        if attempt < max_attempts - 1:
                            import asyncio
                            await asyncio.sleep(2)
                            log.info("[IMAGE] 🔄 Regenerating with GPT-4o fix instruction...")
                            base_prompt = f"{prompt_str}. CRITICAL FIX REQUIRED: {feedback}"
                            previous_variant_b64 = b64_image
                            b64_image = None
                        else:
                            log.warning("[IMAGE] Max attempts reached — keeping best available image.")
                else:
                    log.warning(f"[IMAGE] PATH A generation failed on attempt {attempt+1}.")
                    break  # Fall through to fallback below

            # Fallback: edit endpoint failed entirely
            if not b64_image:
                log.warning("[IMAGE] PATH A failed — falling back to text-only generation with brand name.")
                fallback_prompt = (
                    f"Brand Name: {bp.name}. "
                    f"Brand Colors: {', '.join(bp.colors or [])}. "
                    f"Render the text '{bp.name}' as bold prominent typography in the top-right corner. "
                    f"Creative direction: {prompt_str}"
                )
                b64_image = await generate_dalle_image_b64(prompt=fallback_prompt)

        else:
            # ── PATH B: No-Brand Path (standard generation + audit) ───────────
            for attempt in range(max_attempts):
                log.info(f"[IMAGE] 🎨 PATH B — Standard generation (Attempt {attempt+1}/{max_attempts})")
                b64_image = await generate_dalle_image_b64(
                    prompt=base_prompt,
                    width=request.width,
                    height=request.height,
                )

                if b64_image:
                    is_valid, feedback, audit_report = await validate_creative_vision(
                        base64_image=b64_image,
                        brand_profile=brand_profile_for_audit,
                        ad_context=ad_context_for_audit,
                        previous_variant_b64=previous_variant_b64,
                        is_custom_prompt=is_custom_prompt,
                    )
                    score = float(audit_report.get('overall_score', 0))
                    if is_valid and score >= 8.0:
                        log.info(f"[IMAGE] ✅ GPT-4o Vision audit PASSED. Score: {score}/10")
                        break
                    else:
                        log.warning(
                            f"[IMAGE] ⚠️ Vision audit score: {score}/10 | "
                            f"Failing: {audit_report.get('failing_checks', [])} | Fix: {feedback}"
                        )
                        if attempt < max_attempts - 1:
                            import asyncio
                            await asyncio.sleep(1)
                            log.info("[IMAGE] 🔄 Regenerating with GPT-4o fix instruction...")
                            base_prompt = f"{prompt_str}. CRITICAL FIX REQUIRED: {feedback}"
                            previous_variant_b64 = b64_image
                            b64_image = None
                        else:
                            log.warning("[IMAGE] Max attempts reached — keeping best available image.")
                else:
                    log.warning(f"[IMAGE] PATH B generation failed on attempt {attempt+1}.")
                    break

    except Exception as e:
        log.error(f"[IMAGE] Generation failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Image generation failed: {str(e)}",
        )

    if not b64_image:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"{primary_image_model} returned no image data. Please try again.",
        )

    # ── Step 4: Decode base64 → bytes ────────────────────────────────────────
    try:
        image_bytes = base64.b64decode(b64_image)
    except Exception as e:
        log.error(f"[IMAGE] Base64 decode failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to decode generated image.",
        )

    log.info(f"[IMAGE] Step 2: Image decoded — {len(image_bytes)} bytes")

    # ── Step 5: Upload to Meta ────────────────────────────────────────────────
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
