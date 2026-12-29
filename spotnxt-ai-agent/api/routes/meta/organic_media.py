# api/routes/meta/organic_media.py
"""
Organic Media API Routes — Fetch user's FB/IG posts for ad creation

GET  /api/organic-media/posts       — List organic FB + IG posts (dropdown data)
POST /api/organic-media/use-for-ad  — Download post media → upload to Ad Account → return image_hash/video_id
"""

import logging
from typing import Optional, List, Dict, Any

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from db.session import get_async_db
from models.meta.ad_accounts import MetaAdAccount
from services.meta.meta_api import MetaAdsService

log = logging.getLogger("api.organic_media")
router = APIRouter()
meta_service = MetaAdsService()


# ---------------------------------------------------------------------------
# DB helper
# ---------------------------------------------------------------------------

async def _get_ad_account_with_token(
    db: AsyncSession, user_id: int, fb_account_id: str
):
    """Fetch ad account row with access_token for a given user."""
    try:
        await db.execute(text("SET statement_timeout = 0"))
    except Exception:
        pass  # non-critical; works without on some DB drivers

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
    if not acc.access_token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No Meta access token found. Please reconnect your Meta account.",
        )
    return acc


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------

class ListPostsRequest(BaseModel):
    user_id:       int
    ad_account_id: str = Field(..., description="Meta ad account id, e.g. act_123")
    page_id:       str = Field(..., description="Facebook Page ID")
    platform:      str = Field(
        "all",
        description="'facebook', 'instagram', or 'all' (default: fetch both)",
    )
    limit:         int = Field(25, ge=1, le=100, description="Max posts per platform")
    ig_access_token: Optional[str] = Field(
        None,
        description="Optional: Dedicated Instagram API token. If provided, IG media is fetched directly via graph.instagram.com.",
    )


class UsePostMediaRequest(BaseModel):
    user_id:       int
    ad_account_id: str = Field(..., description="Meta ad account id, e.g. act_123")
    page_id:       str = Field(..., description="Facebook Page ID (needed for page access token)")
    media_url:     str = Field(..., description="The media_url from the selected post")
    media_type:    str = Field("IMAGE", description="IMAGE or VIDEO")


class PostItem(BaseModel):
    post_id:    str
    caption:    str = ""
    media_type: str  # IMAGE or VIDEO
    media_url:  Optional[str] = None
    thumbnail:  Optional[str] = None
    permalink:  Optional[str] = None
    created_at: Optional[str] = None
    platform:   str  # facebook or instagram


# ---------------------------------------------------------------------------
# GET /api/organic-media/posts — Fetch dropdown data
# ---------------------------------------------------------------------------

@router.post(
    "/organic-media/posts",
    summary="Fetch organic FB page posts & IG media for the dropdown",
    tags=["Organic Media"],
)
async def list_organic_posts(
    request: ListPostsRequest,
    db: AsyncSession = Depends(get_async_db),
):
    """
    Returns a combined list of organic posts from Facebook Page and/or Instagram.
    Each item includes a thumbnail URL, caption, and media_type so the frontend
    can render them in a dropdown / grid for the user to pick from.
    """
    account = await _get_ad_account_with_token(db, request.user_id, request.ad_account_id)
    access_token = account.access_token

    all_posts: List[Dict[str, Any]] = []

    # --- Resolve Page Access Token ---
    # The ad account token might lack 'pages_read_engagement' needed to read IG accounts.
    page_token = access_token
    try:
        pages = await meta_service.get_facebook_pages(access_token)
        for page in pages:
            if page.get("id") == request.page_id:
                page_token = page.get("access_token", access_token)
                break
    except Exception as e:
        log.warning(f"[ORGANIC] Failed to fetch page token: {e}")

    # --- Fetch Facebook Page Posts ---
    if request.platform in ("facebook", "all"):
        try:
            fb_posts = await meta_service.fetch_facebook_page_posts(
                page_id=request.page_id,
                access_token=page_token,
                limit=request.limit,
            )
            all_posts.extend(fb_posts)
        except Exception as e:
            log.warning(f"[ORGANIC] Failed to fetch FB posts: {e}")
            # Don't fail the entire request; just skip FB posts

    # --- Fetch Instagram Media ---
    if request.platform in ("instagram", "all"):
        try:
            # Always resolve IG Business Account via Facebook Page for collaborative media
            ig_business_id = None
            try:
                ig_business_id = await meta_service.get_instagram_business_account(
                    page_id=request.page_id,
                    access_token=page_token,
                )
            except Exception as e:
                log.warning(f"[ORGANIC] Failed to resolve IG Business Account: {e}")

            if request.ig_access_token:
                # Direct Instagram API — uses graph.instagram.com with a dedicated IG token
                log.info("[ORGANIC] Fetching IG media via direct Instagram API token")
                ig_media = await meta_service.fetch_instagram_media_direct(
                    ig_access_token=request.ig_access_token,
                    limit=request.limit,
                )
                all_posts.extend(ig_media)
            elif ig_business_id:
                # Fallback: fetch IG media via Facebook Page (needs pages_read_engagement)
                ig_media = await meta_service.fetch_instagram_media(
                    ig_business_id=ig_business_id,
                    access_token=page_token,
                    limit=request.limit,
                )
                all_posts.extend(ig_media)
            else:
                log.info("[ORGANIC] No Instagram Business Account linked to this page.")

            # --- Fetch Collaborative Media (always via graph.facebook.com) ---
            # The collaborative_media edge is ONLY available on graph.facebook.com
            # using the IG Business Account ID + page access token.
            # It does NOT work on graph.instagram.com.
            if ig_business_id:
                try:
                    collab_media = await meta_service.fetch_instagram_collaborative_media(
                        ig_business_id=ig_business_id,
                        access_token=page_token,
                        limit=request.limit,
                    )
                    if collab_media:
                        # Deduplicate: collaborative posts might overlap with regular media
                        existing_ids = {p["post_id"] for p in all_posts if p.get("platform") == "instagram"}
                        new_collab = [c for c in collab_media if c["post_id"] not in existing_ids]
                        all_posts.extend(new_collab)
                        log.info(f"[ORGANIC] Added {len(new_collab)} new collaborative IG posts (deduped from {len(collab_media)})")
                except Exception as e:
                    log.warning(f"[ORGANIC] Failed to fetch collaborative IG media: {e}")

        except Exception as e:
            log.warning(f"[ORGANIC] Failed to fetch IG media: {e}")

    # Sort all posts by created_at timestamp (newest first)
    all_posts.sort(key=lambda x: x.get("created_at") or "", reverse=True)

    log.info(f"[ORGANIC] Returning {len(all_posts)} total posts to frontend")

    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content={
            "status": "success",
            "total": len(all_posts),
            "posts": all_posts,
        },
    )


# ---------------------------------------------------------------------------
# POST /api/organic-media/use-for-ad — Download + Upload to Ad Account
# ---------------------------------------------------------------------------

@router.post(
    "/organic-media/use-for-ad",
    summary="Download media from a selected post and upload it to the Ad Account",
    tags=["Organic Media"],
)
async def use_post_media_for_ad(
    request: UsePostMediaRequest,
    db: AsyncSession = Depends(get_async_db),
):
    """
    When the user selects a post from the dropdown:
    1. Downloads the image/video from the temporary Meta CDN URL.
    2. Uploads it to the user's Meta Ad Account media library.
    3. Returns image_hash (for images) or video_id (for videos).

    The frontend can then use this hash/id in the campaign creation payload
    (in the CreativeSchema.image_hash field).
    """
    account = await _get_ad_account_with_token(db, request.user_id, request.ad_account_id)
    access_token = account.access_token

    # --- Step 1: Download media bytes from CDN ---
    log.info(f"[ORGANIC] Step 1: Downloading media from CDN ({request.media_type})")
    try:
        media_bytes = await meta_service.download_media_from_url(request.media_url)
    except Exception as e:
        log.error(f"[ORGANIC] Media download failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to download media from the post. The URL may have expired. Error: {str(e)}",
        )

    if not media_bytes:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Downloaded media is empty. The URL may have expired.",
        )

    log.info(f"[ORGANIC] Downloaded {len(media_bytes)} bytes")

    # --- Step 2: Upload to Meta Ad Account ---
    media_type = request.media_type.upper()
    result_data: Dict[str, Any] = {"status": "success", "media_type": media_type}

    if media_type == "VIDEO":
        log.info("[ORGANIC] Step 2: Uploading video to Ad Account...")
        try:
            upload_result = await meta_service.upload_video(
                ad_account_id=request.ad_account_id,
                access_token=access_token,
                video_bytes=media_bytes,
                filename="organic_reel.mp4",
            )
            result_data["video_id"] = upload_result.get("id")
            result_data["message"] = (
                "Video uploaded successfully. Note: Meta takes 1-5 minutes to process "
                "videos before they can be used in ad creatives."
            )
        except Exception as e:
            log.error(f"[ORGANIC] Video upload failed: {e}")
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Video upload to Meta failed: {str(e)}",
            )
    else:
        # IMAGE (default)
        log.info("[ORGANIC] Step 2: Uploading image to Ad Account...")
        try:
            upload_result = await meta_service.upload_image(
                ad_account_id=request.ad_account_id,
                access_token=access_token,
                image_bytes=media_bytes,
                filename="organic_post_image.jpg",
            )
            result_data["image_hash"] = upload_result.get("image_hash")
            result_data["image_url"] = upload_result.get("image_url")
            result_data["message"] = "Image uploaded successfully and ready for ad creation."
        except Exception as e:
            log.error(f"[ORGANIC] Image upload failed: {e}")
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Image upload to Meta failed: {str(e)}",
            )

    log.info(f"[ORGANIC] ✅ Upload complete: {result_data}")
    return JSONResponse(status_code=status.HTTP_200_OK, content=result_data)


# ---------------------------------------------------------------------------
# POST /api/organic-media/boost-post — Boost original post directly as an Ad
# ---------------------------------------------------------------------------

class BoostPostRequest(BaseModel):
    user_id:        int
    ad_account_id:  str  = Field(..., description="Meta Ad Account ID, e.g. act_123")
    page_id:        str  = Field(..., description="Facebook Page ID")
    post_id:        str  = Field(..., description="The post_id returned by /organic-media/posts")
    platform:       str  = Field("facebook", description="'facebook' or 'instagram'")
    # Optional: backend auto-resolves from Meta API
    ig_actor_id:    Optional[str] = Field(
        None,
        description="Instagram Actor ID. Leave blank — the backend auto-resolves this.",
    )

    # ─── Campaign Settings ───
    campaign_name:  str  = Field(..., description="Name for the new boost campaign")
    daily_budget:   float = Field(..., gt=0, description="Daily budget in your currency (e.g. 500 for ₹500)")
    currency:       str  = Field("INR", description="Currency code: INR, USD, etc.")

    # ─── Objective & CTA (user-selectable) ───
    objective:      str  = Field(
        "OUTCOME_AWARENESS",
        description=(
            "Meta campaign objective. Options:\n"
            "  • OUTCOME_AWARENESS — Maximize reach (no website URL needed)\n"
            "  • OUTCOME_ENGAGEMENT — Boost post engagement (requires website_url + call_to_action)\n"
            "  • OUTCOME_TRAFFIC — Drive clicks to a URL (requires website_url + call_to_action)\n"
        ),
    )
    call_to_action: Optional[str] = Field(
        None,
        description=(
            "Call-to-action button shown on the ad. Required when objective is "
            "OUTCOME_ENGAGEMENT or OUTCOME_TRAFFIC. Options:\n"
            "  LEARN_MORE, SHOP_NOW, SIGN_UP, BOOK_TRAVEL, CONTACT_US, "
            "DOWNLOAD, GET_QUOTE, APPLY_NOW, ORDER_NOW, SUBSCRIBE, "
            "WATCH_MORE, SEND_MESSAGE, GET_OFFER, NO_BUTTON"
        ),
    )
    website_url:    Optional[str] = Field(
        None,
        description=(
            "Destination URL for the CTA button. Required when call_to_action is provided "
            "or when objective is OUTCOME_ENGAGEMENT / OUTCOME_TRAFFIC."
        ),
    )

    # ─── Targeting ───
    age_min:        int  = Field(18, ge=18, le=65)
    age_max:        int  = Field(65, ge=18, le=65)
    country_codes:  List[str] = Field(
        ["IN"],
        description="List of ISO country codes, e.g. ['IN', 'US']",
    )
    locations:          List[Dict[str, Any]] = Field(default_factory=list)
    geo_locations:      Optional[Dict[str, Any]] = None
    interests:          List[Dict[str, Any]] = Field(default_factory=list)
    custom_audience_id: Optional[str] = None
    partnership_ad_code: Optional[str] = Field(
        None,
        description="Optional Partnership Ad Code from the creator",
    )


# Objectives that MUST have a website_url + call_to_action
_OBJECTIVES_REQUIRING_URL = {"OUTCOME_ENGAGEMENT", "OUTCOME_TRAFFIC", "OUTCOME_SALES"}


@router.post(
    "/organic-media/boost-post",
    summary="Boost an existing organic FB/IG post directly as a Meta Ad",
    tags=["Organic Media"],
)
async def boost_organic_post(
    request: BoostPostRequest,
    db: AsyncSession = Depends(get_async_db),
):
    """
    Takes an existing organic Facebook or Instagram post and turns it into a
    live Meta Ad — without creating new creatives. The original post's content,
    caption, likes, and comments are all preserved exactly as they are.

    Flow:
      1. Creates a Campaign (PAUSED — user enables when ready)
      2. Creates an Ad Set with the specified budget and targeting
      3. Creates an Ad Creative that directly points to the original post
      4. Creates the Ad

    For Facebook posts: uses object_story_id
    For Instagram posts/Reels: uses source_instagram_media_id

    Returns campaign_id, adset_id, creative_id, ad_id.
    """
    account = await _get_ad_account_with_token(db, request.user_id, request.ad_account_id)
    access_token = account.access_token

    # Note: ig_actor_id is optional — the backend will auto-resolve it
    # from Meta's API using the ad_account_id and page_id.

    # Validate: objectives that need a URL must have website_url + call_to_action
    objective_upper = request.objective.upper()
    if objective_upper in _OBJECTIVES_REQUIRING_URL:
        if not request.website_url or not request.call_to_action:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"The objective '{objective_upper}' requires both 'website_url' and "
                    f"'call_to_action'. For example:\n"
                    f"  \"website_url\": \"https://yoursite.com\",\n"
                    f"  \"call_to_action\": \"LEARN_MORE\"\n\n"
                    f"If you don't have a website URL, use objective 'OUTCOME_AWARENESS' instead."
                ),
            )

    # Format the CTA to match Meta's expected enum (e.g., "LEARN MORE" -> "LEARN_MORE")
    if request.call_to_action:
        request.call_to_action = request.call_to_action.upper().replace(" ", "_")

    # Validate: if a CTA button is provided it always needs a destination URL
    if request.call_to_action and request.call_to_action != "NO_BUTTON":
        if not request.website_url:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"The call_to_action '{request.call_to_action}' requires a 'website_url'. "
                    f"Please provide a destination URL, or omit call_to_action to boost "
                    f"without a CTA button."
                ),
            )

    # Convert major currency units → minor units (cents/paise) for Meta API
    CURRENCY_MULTIPLIERS = {
        "INR": 100, "USD": 100, "EUR": 100, "GBP": 100,
        "AED": 100, "SGD": 100, "AUD": 100,
    }
    multiplier = CURRENCY_MULTIPLIERS.get(request.currency.upper(), 100)
    daily_budget_cents = int(request.daily_budget * multiplier)

    # Build Meta targeting spec
    targeting = {
        "age_min": request.age_min,
        "age_max": request.age_max,
        "targeting_automation": {"advantage_audience": 0},
    }

    if request.locations:
        countries = [
            loc.get("key", loc.get("country_code", loc.get("country", "")))
            for loc in request.locations
            if loc.get("key") or loc.get("country_code") or loc.get("country")
        ]
        if countries:
            targeting["geo_locations"] = {"countries": countries}
    elif request.geo_locations:
        from services.meta.campaign_publisher import _resolve_geo_locations
        resolved_geo = await _resolve_geo_locations(
            raw_geo=request.geo_locations,
            meta=meta_service,
            ad_account_id=request.ad_account_id,
            access_token=access_token,
        )
        targeting["geo_locations"] = resolved_geo
    else:
        targeting["geo_locations"] = {"countries": request.country_codes}

    # Custom Audience & Interests
    if request.custom_audience_id:
        targeting["custom_audiences"] = [{"id": request.custom_audience_id}]
        log.info(f"[TARGETING] Using custom audience: {request.custom_audience_id}")
    else:
        if request.interests:
            from services.meta.campaign_publisher import _resolve_interests
            resolved_interests = await _resolve_interests(
                raw_interests=request.interests,
                meta=meta_service,
                ad_account_id=request.ad_account_id,
                access_token=access_token,
            )
            if resolved_interests:
                targeting["flexible_spec"] = [{"interests": resolved_interests}]

    log.info(
        f"[BOOST] Starting boost: user={request.user_id} post={request.post_id} "
        f"platform={request.platform} budget={request.daily_budget}{request.currency} "
        f"objective={objective_upper} cta={request.call_to_action}"
    )

    try:
        result = await meta_service.boost_post(
            ad_account_id=request.ad_account_id,
            access_token=access_token,
            page_id=request.page_id,
            post_id=request.post_id,
            platform=request.platform,
            campaign_name=request.campaign_name,
            daily_budget_cents=daily_budget_cents,
            targeting=targeting,
            objective=objective_upper,
            ig_actor_id=request.ig_actor_id,
            creative_name=f"{request.campaign_name} — Boosted Post Creative",
            call_to_action=request.call_to_action,
            website_url=request.website_url,
            partnership_ad_code=request.partnership_ad_code,
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))
    except Exception as e:
        log.error(f"[BOOST] Failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Boost failed: {str(e)}",
        )

    log.info(f"[BOOST] ✅ Success: {result}")
    return JSONResponse(
        status_code=status.HTTP_201_CREATED,
        content={
            "status":      "success",
            "message":     (
                "Post boosted successfully! The campaign is currently PAUSED. "
                "Go to your Meta Ads Manager to review and activate it."
            ),
            "platform":    request.platform,
            "post_id":     request.post_id,
            "objective":   objective_upper,
            "call_to_action": request.call_to_action,
            "campaign_id": result["campaign_id"],
            "adset_id":    result["adset_id"],
            "creative_id": result["creative_id"],
            "ad_id":       result["ad_id"],
        },
    )

