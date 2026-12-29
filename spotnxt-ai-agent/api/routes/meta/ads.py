# /api/routes/ads.py

import logging
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, status
from sqlalchemy.orm import Session, joinedload
from sqlalchemy.ext.asyncio import AsyncSession # <-- Import AsyncSession for type hinting
from typing import List, Optional

# --- Core Application Imports ---
# --- FIX: Import AsyncSessionLocal for the background task ---
from db.session import get_db, SessionLocal, AsyncSessionLocal
from models.user import User
from models.meta.ad_accounts import MetaAdAccount, MetaOAuthAccount
# --- Import all campaign models ---
from models.meta.campaign import MetaCampaign, CampaignDailySummary, CampaignBreakdownInsights
from models.meta.ad_set import MetaAdSet
from models.meta.ads import MetaAd

# --- Corrected Service and Auth Imports ---
from services.meta.campaign_data import get_campaign_data_with_fallback, run_fast_sync, run_background_sync
from services.meta.meta_api import MetaAdsService
from api.routes.auth import get_current_user

from sqlalchemy import desc, or_
from datetime import datetime, timezone, timedelta

# --- Corrected Schema Import ---
from schemas.meta.ads import AdAccountResponse, CampaignResponseWithInsights, FacebookPagesResponse

# --- Setup ---
router = APIRouter()
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


# --- API Endpoints ---

@router.get(
    "/meta/accounts",
    response_model=List[AdAccountResponse],
    summary="List User's Ad Accounts"
)
async def list_user_ad_accounts(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Retrieves all Meta Ad Accounts linked to the currently authenticated user.
    """
    # This is a synchronous endpoint, so db.query() is correct here.
    ad_accounts = db.query(MetaAdAccount).filter(MetaAdAccount.user_id == current_user.id).all()
    if not ad_accounts:
        raise HTTPException(status_code=404, detail="No Meta ad accounts have been linked to this user.")
    return ad_accounts


@router.get(
    "/meta/campaigns/{account_fb_id}",
    response_model=List[CampaignResponseWithInsights],
    summary="List Campaigns for an Ad Account"
)
async def list_campaigns_for_account(
    account_fb_id: str,
    background_tasks: BackgroundTasks,
    recent_only: bool = False,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Smart sync strategy:
    - First visit (DB empty): await fast sync inline → return populated data immediately
    - Subsequent visits (DB has data): return instantly, schedule background refresh
    """
    ad_account = db.query(MetaAdAccount).filter(
        MetaAdAccount.fb_account_id == account_fb_id,
        MetaAdAccount.user_id == current_user.id
    ).first()

    if not ad_account:
        raise HTTPException(status_code=404, detail="Ad account not found or you do not have permission to access it.")

    # Check if we have any campaigns in DB for this account
    campaign_count = db.query(MetaCampaign).filter(
        MetaCampaign.ad_account_id == ad_account.id
    ).count()

    if campaign_count == 0:
        # FIRST VISIT: No data in DB yet → await fast sync inline (~5-10 sec)
        # This ensures the user sees campaigns on the FIRST page load, no refresh needed.
        logger.info(f"First visit for account {account_fb_id} — running inline fast sync...")
        await run_fast_sync(ad_account.id, start_date=start_date, end_date=end_date)
    else:
        # SUBSEQUENT VISITS: Data already in DB → schedule background refresh
        background_tasks.add_task(run_fast_sync, ad_account.id, start_date, end_date)

    # Eagerly load campaigns and their insights from the local database
    query = (
        db.query(MetaCampaign)
        .options(
            joinedload(MetaCampaign.daily_summaries),
            joinedload(MetaCampaign.ad_sets).joinedload(MetaAdSet.daily_summaries),
            joinedload(MetaCampaign.ad_sets).joinedload(MetaAdSet.ads).joinedload(MetaAd.daily_summaries)
        )
        .filter(MetaCampaign.ad_account_id == ad_account.id)
        .filter(~MetaCampaign.status.in_(['DELETED', 'ARCHIVED']))
    )

    if start_date and end_date:
        try:
            start_dt = datetime.strptime(start_date, "%Y-%m-%d").date()
            end_dt = datetime.strptime(end_date, "%Y-%m-%d").date()
            query = query.filter(
                MetaCampaign.daily_summaries.any(
                    (CampaignDailySummary.date >= start_dt) & 
                    (CampaignDailySummary.date <= end_dt)
                )
            )
        except ValueError:
            pass
    elif recent_only:
        thirty_days_ago = datetime.now(timezone.utc).date() - timedelta(days=30)
        query = query.filter(
            or_(
                MetaCampaign.status == 'ACTIVE',
                MetaCampaign.daily_summaries.any(CampaignDailySummary.date >= thirty_days_ago)
            )
        )

    db_campaigns = query.order_by(MetaCampaign.name).all()

    return db_campaigns


@router.get(
    "/meta/pages",
    response_model=FacebookPagesResponse,
    summary="List User's Facebook Pages",
    tags=["Meta Ads Data"]
)
async def list_user_facebook_pages(
    ad_account_id: Optional[str] = None,
    meta_access_token: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Fetch all Facebook Pages associated with the user's Meta account.

    Token resolution priority:
    1. `meta_access_token` query param — use it directly (caller supplies a fresh token).
    2. MetaOAuthAccount token (longest = most likely a full User Access Token).
    3. MetaAdAccount.access_token fallback.

    Requires `pages_show_list` permission on the token.
    """
    # --- 1. Use caller-supplied token if provided ---
    if meta_access_token:
        user_access_token = meta_access_token
        logger.info(f"[PAGES] Using caller-supplied token len={len(user_access_token)}")
    else:
        # --- 2. Look up the linked ad account for this user ---
        query = db.query(MetaAdAccount).filter(MetaAdAccount.user_id == current_user.id)
        if ad_account_id:
            # DB stores fb_account_id WITH the "act_" prefix (e.g. "act_1606114613341926").
            normalised_id = ad_account_id if ad_account_id.startswith("act_") else f"act_{ad_account_id}"
            ad_account = query.filter(MetaAdAccount.fb_account_id == normalised_id).first()
        else:
            ad_account = query.first()

        if not ad_account or not ad_account.access_token:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No linked Meta ad accounts found for this user. Please connect an account first."
            )

        # --- 3. Prefer the longer OAuth User Access Token from MetaOAuthAccount ---
        # /me/accounts requires pages_show_list — the OAuth token is the full user token;
        # the ad account token is often scoped only to ads and returns [].
        oauth_accounts = (
            db.query(MetaOAuthAccount)
            .filter(MetaOAuthAccount.user_id == current_user.id)
            .all()
        )
        user_access_token = ad_account.access_token
        latest_oauth = (
            db.query(MetaOAuthAccount)
            .filter(MetaOAuthAccount.user_id == current_user.id)
            .filter(MetaOAuthAccount.token_expires_at > datetime.now(timezone.utc)) # Only get unexpired tokens
            .order_by(desc(MetaOAuthAccount.token_expires_at)) # Get the one that expires furthest in the future
            .first()
        )

        if latest_oauth and latest_oauth.access_token:
            user_access_token = latest_oauth.access_token
            logger.info(f"[PAGES] Using valid DB OAuth token len={len(user_access_token)}")
        else:
            user_access_token = ad_account.access_token
            logger.info("[PAGES] No valid OAuth token found, falling back to Ad Account token")
        logger.info(f"[PAGES] Using DB token len={len(user_access_token)} for /me/accounts")

    meta = MetaAdsService()
    try:
        raw_pages = await meta.get_facebook_pages(user_access_token)

        # Transform nested Meta 'picture' object to a flat URL string
        processed_pages = []
        for p in raw_pages:
            pic_url = None
            if p.get("picture") and isinstance(p["picture"], dict):
                pic_url = p["picture"].get("data", {}).get("url")

            processed_pages.append({
                "id":      p.get("id"),
                "name":    p.get("name"),
                "picture": pic_url
            })

        return {"pages": processed_pages}

    except Exception as e:
        logger.error(f"[PAGES] Failed to fetch Facebook pages: {e}")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Meta API error: {str(e)}"
        )

@router.get(
    "/meta/applications/{account_fb_id}",
    summary="List Advertisable Applications for an Ad Account",
    tags=["Meta Ads Data"]
)
async def list_advertisable_applications(
    account_fb_id: str,
    meta_access_token: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Fetch all applications that are eligible to be advertised by the given ad account.
    """
    if meta_access_token:
        user_access_token = meta_access_token
    else:
        normalised_id = account_fb_id if account_fb_id.startswith("act_") else f"act_{account_fb_id}"
        ad_account = db.query(MetaAdAccount).filter(
            MetaAdAccount.fb_account_id == normalised_id,
            MetaAdAccount.user_id == current_user.id
        ).first()
        if not ad_account:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Ad account not found."
            )
        # Prefer the longer OAuth User Access Token
        latest_oauth = (
            db.query(MetaOAuthAccount)
            .filter(MetaOAuthAccount.user_id == current_user.id)
            .filter(MetaOAuthAccount.token_expires_at > datetime.now(timezone.utc))
            .order_by(desc(MetaOAuthAccount.token_expires_at))
            .first()
        )
        user_access_token = None
        if latest_oauth and latest_oauth.access_token:
            user_access_token = latest_oauth.access_token
        elif ad_account.access_token:
            user_access_token = ad_account.access_token
        if not user_access_token:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Meta access token missing. Please reconnect your Meta account."
            )
    meta = MetaAdsService()
    try:
        applications = await meta.get_advertisable_applications(account_fb_id, user_access_token)
        return {"applications": applications}
    except Exception as e:
        logger.error(f"[APPLICATIONS] Failed to fetch applications: {e}")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Meta API error: {str(e)}"
        )
