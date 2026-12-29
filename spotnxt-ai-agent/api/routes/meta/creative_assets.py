# api/routes/meta/creative_assets.py
"""
Creative Asset Upload & Compositing API Routes

POST /api/creative/upload-assets   — Flexible: accepts any combination of
                                     URL + multiple images + custom instructions
POST /api/creative/composite-single — Recomposite one ad (retry/A-B test)

Design Principles:
- URL, images, and custom_instructions are all OPTIONAL individually
  but at least one must be provided.
- The AI reads the instructions and decides:
    * remove_bg (background removal) — true only if user implies cutout
    * image_usage_intent — how to layer the images
- Images used as-is by default (zero forced modification)
- No manual remove_bg flag — the AI handles it
"""

import base64
import asyncio
import logging
import httpx
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from db.session import get_async_db
from models.meta.ad_accounts import MetaAdAccount
from models.brand_profile import BrandProfile
from models.user import User
from services.meta.asset_compositor import (
    composite_ad,
    generate_background,
    generate_brand_creative,
    image_bytes_to_b64,
    remove_background,
)
from services.meta.campaign_generator import generate_campaign_from_assets
from services.meta.meta_api import MetaAdsService
from services.meta.image_generator import analyze_image_vision

log    = logging.getLogger("api.creative_assets")
router = APIRouter()


# ---------------------------------------------------------------------------
# Schema (for composite-single retry endpoint)
# ---------------------------------------------------------------------------

class CompositeSingleRequest(BaseModel):
    ad_account_id:  str
    user_id:        int
    background_b64: str              = Field(..., description="b64 of background image")
    overlay_images: List[str]        = Field(default=[], description="b64 images to layer on top (as-is)")
    headline:       str              = Field("", description="Headline text")
    sub_text:       str              = Field("", description="Sub-text")
    width:          int              = 1080
    height:         int              = 1080
    upload_to_meta: bool             = False
    brand_profile_id: Optional[int]  = Field(None, description="Brand Profile ID for custom colors/fonts")


# ---------------------------------------------------------------------------
# DB helper — with statement timeout bypass
# ---------------------------------------------------------------------------

async def _get_ad_account(db: AsyncSession, user_id: int, fb_account_id: str):
    """
    Fetch ad account details.
    Sets statement_timeout=0 to bypass Supabase pooler's default timeout
    (same fix used in images.py).
    """
    try:
        # Bypass statement timeout for this session
        await db.execute(text("SET statement_timeout = 0"))

        result = await db.execute(
            select(
                MetaAdAccount.id,
                MetaAdAccount.fb_account_id,
                MetaAdAccount.access_token,
            ).where(
                MetaAdAccount.fb_account_id == fb_account_id,
                MetaAdAccount.user_id == user_id,
            )
        )
        acc = result.one_or_none()
        if not acc:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Ad account '{fb_account_id}' not found or access denied for user {user_id}.",
            )
        return acc
    except HTTPException:
        raise
    except Exception as e:
        log.error(f"[CREATIVE] DB lookup failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database temporarily unavailable. Please try again in a moment.",
        )


# ---------------------------------------------------------------------------
# POST /api/creative/upload-assets
# ---------------------------------------------------------------------------

@router.post(
    "/creative/upload-assets",
    summary="Upload images + URL + instructions → generate full composited campaign",
    tags=["Creative Assets"],
)
async def upload_assets_and_generate(
    user_id:             int            = Form(...),
    ad_account_id:       str            = Form(...),
    custom_instructions: str            = Form(
        ...,
        description=(
            "Tell the AI exactly what to do. The more specific, the better.\n"
            "Examples:\n"
            "• 'I am a politician. Add my photo to every ad. Focus on local elections in Chennai. Make it urgent.'\n"
            "• 'These are our product photos. Create 6 ad variations with the tagline: Taste the Difference.'\n"
            "• 'Use the banner exactly as uploaded. Just add our college name and admission date.'\n"
            "• 'I have a logo and a photo of my restaurant. Create food ads for Instagram targeting foodies.'"
        ),
    ),
    product_url:  Optional[str] = Form(None,  description="Optional product/business URL — AI will scrape it"),
    location:     str           = Form("IN",   description="2-letter country code"),
    daily_budget: float         = Form(20.0,   ge=1.0),
    objective:    Optional[str] = Form(None,   description="e.g. OUTCOME_AWARENESS, OUTCOME_LEADS"),
    images: Optional[List[UploadFile]] = File(
        None,
        description=(
            "Upload 1 or more images of any type:\n"
            "headshots, logos, product shots, banners, event posters — anything.\n"
            "The AI reads your `custom_instructions` to decide how to use them.\n"
            "Images are used as-is unless your instructions imply a cutout/background removal."
        ),
    ),
    brand_profile_id: Optional[str] = Form(None, description="Optional Brand Profile ID for colors/fonts"),
    db: AsyncSession = Depends(get_async_db),
):
    """
    Fully flexible creative pipeline:
    - URL only → scrape + campaign generation (same as /api/generate-campaign)
    - Images only → AI understands from instructions, composites images directly
    - URL + images → scrape the URL AND use images as creative overlays
    - Custom instructions only → AI generates full campaign from description
    - Any combination works — the AI reads the instructions and decides everything
    """
    # ====== EARLY DEBUG LOGGING ======
    print(f"\n{'='*60}")
    print(f"[CREATIVE] 🔥 ENDPOINT HIT! upload_assets_and_generate called")
    print(f"[CREATIVE] user_id={user_id}, ad_account_id={ad_account_id}")
    print(f"[CREATIVE] custom_instructions={custom_instructions[:80] if custom_instructions else 'NONE'}...")
    print(f"[CREATIVE] product_url={product_url}")
    print(f"[CREATIVE] location={location}, daily_budget={daily_budget}, objective={objective}")
    print(f"[CREATIVE] images count: {len(images) if images else 0}")
    print(f"{'='*60}\n")
    log.info(f"[CREATIVE] 🔥 ENDPOINT HIT! user={user_id}, account={ad_account_id}")
    # ====== END EARLY DEBUG ======

    # At least one input required
    has_url    = bool(product_url and product_url.strip())
    has_images = bool(images)
    has_instr  = bool(custom_instructions and custom_instructions.strip())

    if not (has_url or has_images or has_instr):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide at least one of: product_url, images, or custom_instructions.",
        )

    # --- Validate ad account (with 10s timeout to avoid infinite hang) ---
    print(f"[CREATIVE] 📡 Looking up ad account in DB...")
    access_token = None
    db_success   = False
    try:
        account = await asyncio.wait_for(
            _get_ad_account(db, user_id, ad_account_id),
            timeout=10.0
        )
        access_token = account.access_token
        db_success   = True
        print(f"[CREATIVE] ✅ Ad account found! Token present: {bool(access_token)}")
    except asyncio.TimeoutError:
        print(f"[CREATIVE] ⚠️ DB lookup timed out after 10s. Skipping — will generate campaign without Meta upload.")
        log.warning("[CREATIVE] DB lookup timed out. Continuing without Meta upload capability.")
    except HTTPException:
        raise
    except Exception as e:
        print(f"[CREATIVE] ⚠️ DB lookup failed: {e}. Continuing without Meta upload.")
        log.warning(f"[CREATIVE] DB error: {e}. Continuing.")

    # --- Fetch User Tier ---
    user_tier = "STARTER"
    try:
        res = await db.execute(select(User).where(User.id == user_id))
        user_record = res.scalar_one_or_none()
        if user_record and user_record.is_premium:
            user_tier = "PREMIUM"
    except Exception as e:
        log.warning(f"[CREATIVE] Failed to fetch User profile: {e}")

    # --- Fetch Brand Profile (if provided) ---
    brand_colors = None
    brand_font = None
    brand_logo_bytes = None
    brand_name = ""
    brand_profile_data = None
    if brand_profile_id:
        try:
            res = await db.execute(select(BrandProfile).where(BrandProfile.id == brand_profile_id, BrandProfile.user_id == user_id))
            bp = res.scalar_one_or_none()
            if bp:
                brand_colors = bp.colors
                brand_font = bp.primary_font
                brand_name = bp.name or ""
                brand_profile_data = {
                    "name": bp.name,
                    "adjectives": bp.adjectives,
                    "market_positioning": bp.market_positioning,
                    "colors": bp.colors,
                    "primary_font": bp.primary_font,
                    "logo_url": bp.logo_url,
                }
                log.info(f"[CREATIVE] Extracted brand colors/fonts for Brand ID {brand_profile_id}")
                
                # Fetch logo bytes if logo_url is present
                if getattr(bp, "logo_url", None):
                    try:
                        async with httpx.AsyncClient() as client:
                            resp = await client.get(bp.logo_url, timeout=10.0)
                            if resp.status_code == 200:
                                brand_logo_bytes = resp.content
                                log.info(f"[CREATIVE] Downloaded brand logo from {bp.logo_url}")
                    except Exception as e:
                        log.warning(f"[CREATIVE] Failed to download brand logo: {e}")
        except Exception as e:
            log.warning(f"[CREATIVE] Failed to fetch Brand Profile: {e}")

    # --- Read all uploaded image bytes ---
    uploaded_bytes: List[bytes] = []
    vision_descriptions: List[str] = []
    if images:
        for img_file in images:
            raw = await img_file.read()
            if raw:
                uploaded_bytes.append(raw)
                log.info(f"[CREATIVE] Received: {img_file.filename} ({len(raw)} bytes)")
                
                # Extract visual description using GPT-4o
                try:
                    b64_img = base64.b64encode(raw).decode('utf-8')
                    desc = await analyze_image_vision(b64_img)
                    if desc:
                        vision_descriptions.append(desc)
                except Exception as e:
                    log.warning(f"[CREATIVE] Vision extraction failed: {e}")

    # --- Step 1: Generate Campaign Structure (AI decides everything) ---
    log.info(f"[CREATIVE] Generating campaign. URL={has_url}, images={len(uploaded_bytes)}, instructions={has_instr}")
    try:
        campaign = await generate_campaign_from_assets(
            custom_instructions=custom_instructions or "",
            product_url=product_url or "",
            num_images=len(uploaded_bytes),
            subject_b64=base64.b64encode(uploaded_bytes[0]).decode() if uploaded_bytes else None,
            budget=daily_budget,
            location=location,
            objective=objective,
            brand_profile=brand_profile_data,
        )
    except Exception as e:
        log.error(f"[CREATIVE] Campaign generation failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Campaign AI generation failed: {str(e)}",
        )

    compositing_meta = campaign.get("asset_compositing", {})
    ai_remove_bg     = compositing_meta.get("remove_bg", False)
    headline         = compositing_meta.get("suggested_headline", "")
    sub_text         = compositing_meta.get("suggested_sub_text", "")
    bg_scenes        = compositing_meta.get("background_scenes", [])

    log.info(f"[CREATIVE] AI decision — remove_bg={ai_remove_bg}, intent={compositing_meta.get('image_usage_intent')}")

    # --- Step 2: Optionally remove background (AI decided) ---
    processed_images: List[bytes] = []
    if uploaded_bytes:
        if ai_remove_bg:
            log.info("[CREATIVE] Step 2: AI requested background removal...")
            for raw in uploaded_bytes:
                try:
                    processed_images.append(remove_background(raw))
                except Exception as e:
                    log.warning(f"[CREATIVE] BG removal failed ({e}). Using original.")
                    processed_images.append(raw)
        else:
            # Use 100% as-is — no modification at all
            processed_images = uploaded_bytes
            log.info(f"[CREATIVE] Step 2: Using {len(processed_images)} image(s) exactly as uploaded.")

    # --- Steps 3 & 4: Generate creatives per ad ---
    log.info("[CREATIVE] Steps 3-4: Generating AI creatives...")
    ad_sets          = campaign.get("ad_sets", [])
    total_composited = 0
    image_count      = len(processed_images)

    # Determine if this request should use the AI-first brand creative pipeline.
    # Conditions: user is PREMIUM/GROWTH/ENTERPRISE and a brand profile is present.
    use_brand_ai_pipeline = (
        user_tier != "STARTER"
        and brand_profile_data is not None
    )

    log.info(
        f"[CREATIVE] Routing: {'AI-First Brand Pipeline (gpt-image-2)' if use_brand_ai_pipeline else 'STARTER Pillow Pipeline'}"
        f" | user_tier={user_tier} | brand_profile={'YES' if brand_profile_data else 'NO'}"
    )

    for adset_idx, ad_set in enumerate(ad_sets):
        funnel_stage = ad_set.get("funnel_stage", "COLD")

        for ad_idx, ad in enumerate(ad_set.get("ads", [])):
            try:
                if use_brand_ai_pipeline:
                    # ─────────────────────────────────────────────────────────
                    # AI-FIRST PATH (PREMIUM + brand profile)
                    # Use each ad's own AI-generated image_prompt so every
                    # creative is campaign-specific, not a generic background.
                    # The logo is passed directly to gpt-image-2 as image input.
                    # ─────────────────────────────────────────────────────────
                    ad_image_prompt = ad.get("image_prompt", "")
                    if not ad_image_prompt:
                        ad_image_prompt = (
                            f"A professional {funnel_stage}-stage social media ad creative. "
                            "High-contrast, scroll-stopping visual composition."
                        )

                    # Enrich the prompt with any vision descriptions from uploaded images
                    if vision_descriptions:
                        combined_desc = " ".join(vision_descriptions)
                        ad_image_prompt += (
                            f" Must authentically incorporate these visual elements: {combined_desc}"
                        )

                    log.info(
                        f"[CREATIVE] 🎨 AI-First: Generating brand creative for "
                        f"'{ad.get('ad_name')}' (adset {adset_idx}, ad {ad_idx})"
                    )

                    creative_bytes = await generate_brand_creative(
                        brand_profile=brand_profile_data,
                        image_prompt=ad_image_prompt,
                        logo_bytes=brand_logo_bytes,    # None triggers text-only fallback
                        logo_filename="logo.png",
                        size="1024x1024",
                    )

                    ad["composited_preview_b64"] = image_bytes_to_b64(creative_bytes)
                    ad["background_b64"]         = image_bytes_to_b64(creative_bytes)

                else:
                    # ─────────────────────────────────────────────────────────
                    # STARTER PATH — original Pillow compositing pipeline
                    # Generate a background then stamp logo/text with Pillow.
                    # ─────────────────────────────────────────────────────────
                    if bg_scenes:
                        bg_prompt = bg_scenes[adset_idx % len(bg_scenes)]
                    else:
                        bg_prompt = (
                            f"A professional photorealistic background for a {funnel_stage} stage ad campaign. "
                            "No people, no text, cinematic lighting."
                        )

                    if vision_descriptions:
                        combined_desc = " ".join(vision_descriptions)
                        bg_prompt += (
                            f" Must precisely include and natively recreate these elements into the scene: {combined_desc}"
                        )

                    try:
                        background_bytes = await generate_background(bg_prompt, user_tier=user_tier)
                    except Exception as e:
                        log.warning(f"[CREATIVE] Background gen failed for adset {adset_idx}: {e}")
                        continue

                    # Cycle uploaded images across ads
                    overlay = None
                    if processed_images and not vision_descriptions:
                        linear_idx = (adset_idx * len(ad_set.get("ads", [])) + ad_idx) % image_count
                        overlay    = processed_images[linear_idx]

                    ad_headline = ad.get("ad_copy", {}).get("headline", headline)
                    ad_sub      = ad.get("ad_copy", {}).get("description", sub_text)

                    composited = composite_ad(
                        background_bytes=background_bytes,
                        subject_bytes   =overlay,
                        logo_bytes      =brand_logo_bytes,
                        headline        =ad_headline,
                        sub_text        =ad_sub,
                        brand_colors    =brand_colors,
                        brand_font      =brand_font,
                        brand_name      =brand_name,
                    )

                    ad["composited_preview_b64"] = image_bytes_to_b64(composited)
                    ad["background_b64"]         = image_bytes_to_b64(background_bytes)
                    creative_bytes = composited

                # Upload final creative to Meta (shared for both paths)
                if access_token:
                    try:
                        meta = MetaAdsService()
                        res  = await meta.upload_image(
                            ad_account_id=ad_account_id,
                            access_token =access_token,
                            image_bytes  =creative_bytes,
                            filename     ="brand_creative.png",
                        )
                        ad["creative"]["image_hash"] = res.get("image_hash", "")
                        ad["creative"]["image_url"]  = res.get("image_url",  "")
                    except Exception as upl:
                        log.warning(f"[CREATIVE] Meta upload skipped: {upl}")

                total_composited += 1
                log.info(f"[CREATIVE] ✅ {ad.get('ad_name')} creative generated.")

            except Exception as ce:
                log.error(f"[CREATIVE] Creative generation failed for {ad.get('ad_name')}: {ce}")

    log.info(f"[CREATIVE] Done. {total_composited} creatives generated.")

    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content={
            "status":                "success",
            "total_images_uploaded": image_count,
            "total_ads_composited":  total_composited,
            "ai_decisions": {
                "remove_bg":          ai_remove_bg,
                "image_usage_intent": compositing_meta.get("image_usage_intent"),
            },
            "generated": campaign,
        },
    )


# ---------------------------------------------------------------------------
# POST /api/creative/composite-single — retry / A-B test
# ---------------------------------------------------------------------------

@router.post(
    "/creative/composite-single",
    summary="Recomposite a single ad: swap text, swap image, keep same background",
    tags=["Creative Assets"],
)
async def composite_single_ad(
    request: CompositeSingleRequest,
    db:      AsyncSession = Depends(get_async_db),
):
    def _decode(b64: Optional[str]) -> Optional[bytes]:
        if not b64:
            return None
        try:
            return base64.b64decode(b64)
        except Exception:
            raise HTTPException(status_code=422, detail="Invalid base64 data.")

    bg_bytes      = _decode(request.background_b64)
    overlay_bytes = _decode(request.overlay_images[0]) if request.overlay_images else None

    brand_colors = None
    brand_font = None
    brand_logo_bytes = None
    brand_name = ""
    if request.brand_profile_id:
        try:
            res = await db.execute(select(BrandProfile).where(BrandProfile.id == request.brand_profile_id, BrandProfile.user_id == request.user_id))
            bp = res.scalar_one_or_none()
            if bp:
                brand_colors = bp.colors
                brand_font = bp.primary_font
                brand_name = bp.name or ""
                if getattr(bp, "logo_url", None):
                    try:
                        async with httpx.AsyncClient() as client:
                            resp = await client.get(bp.logo_url, timeout=10.0)
                            if resp.status_code == 200:
                                brand_logo_bytes = resp.content
                    except Exception:
                        pass
        except Exception as e:
            log.warning(f"[CREATIVE] Failed to fetch Brand Profile: {e}")

    try:
        composited = composite_ad(
            background_bytes=bg_bytes,
            subject_bytes   =overlay_bytes,
            logo_bytes      =brand_logo_bytes,
            headline        =request.headline,
            sub_text        =request.sub_text,
            width           =request.width,
            height          =request.height,
            brand_colors    =brand_colors,
            brand_font      =brand_font,
            brand_name      =brand_name,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Compositing failed: {str(e)}")

    result: dict = {
        "status":                 "success",
        "composited_preview_b64": image_bytes_to_b64(composited),
    }

    if request.upload_to_meta:
        account = await _get_ad_account(db, request.user_id, request.ad_account_id)
        if account.access_token:
            try:
                meta = MetaAdsService()
                res  = await meta.upload_image(
                    ad_account_id=request.ad_account_id,
                    access_token =account.access_token,
                    image_bytes  =composited,
                    filename     ="composited_ad.png",
                )
                result["image_hash"] = res.get("image_hash", "")
                result["image_url"]  = res.get("image_url",  "")
            except Exception as e:
                result["meta_upload_error"] = str(e)

    return JSONResponse(status_code=status.HTTP_200_OK, content=result)


# ---------------------------------------------------------------------------
# POST /api/creative/generate-video — Vertex AI Veo 3.1
# ---------------------------------------------------------------------------

class GenerateVideoRequest(BaseModel):
    prompt: str = Field(..., description="The text prompt to generate a video")
    creative_id: str = Field(default="generated", description="Optional ID for organizing S3 storage")

@router.post(
    "/creative/generate-video",
    summary="Generate a video using Google Vertex AI (Veo 3.1) and upload to S3",
    tags=["Creative Assets"],
)
async def generate_veo_video(request: GenerateVideoRequest):
    """
    1. Sends text prompt to Veo 3.1 fast-generate model.
    2. Receives raw video bytes.
    3. Uploads raw bytes directly to AWS S3.
    4. Returns the public S3 URL.
    """
    from services.google.vertex_video import veo_generator
    from services.external_storage import store_raw_video_bytes
    
    if not veo_generator.model:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, 
            detail="Vertex AI model not properly initialized. Check credentials."
        )
        
    try:
        # Step 1: Generate video bytes using Vertex AI
        video_bytes = await veo_generator.generate_video(request.prompt)
        
        # Step 2: Upload to S3
        s3_url, asset_type = await store_raw_video_bytes(
            video_bytes=video_bytes, 
            creative_id=request.creative_id,
            extension=".mp4"
        )
        
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={
                "status": "success",
                "video_url": s3_url,
                "asset_type": asset_type.value if hasattr(asset_type, "value") else str(asset_type)
            }
        )
        
    except Exception as e:
        log.error(f"[VEO] Video generation failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Video generation failed: {str(e)}"
        )
