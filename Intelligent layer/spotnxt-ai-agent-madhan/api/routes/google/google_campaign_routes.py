# api/routes/google/google_campaign_routes.py
"""
Google Ads Campaign Management Routes (Scenario C)

Provides REST endpoints for the frontend to interact with Google Ads data.
Follows the same patterns as existing Meta endpoints under /api/google/.
"""

import logging
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from db.session import get_async_db
from models.user import User
from models.google.google_ad_account import GoogleAdAccount
from models.google.google_campaign import GoogleCampaign
from models.google.google_ad_group import GoogleAdGroup
from models.google.google_ads import GoogleAd
from models.google.google_campaign_daily import GoogleCampaignDaily
from api.routes.auth import get_current_user

log = logging.getLogger("google_campaign_routes")

router = APIRouter(prefix="/google/campaigns", tags=["Google Ads Campaigns"])


# =============================================================================
# LIST CAMPAIGNS
# =============================================================================

@router.get("/")
async def list_google_campaigns(
    account_id: Optional[int] = Query(None, description="Internal Google Ad Account ID"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_db),
):
    """
    GET /api/google/campaigns/
    List all Google campaigns for the user, optionally filtered by account.
    """
    user_id = current_user.id
    
    # Find user's Google ad accounts
    query = select(GoogleAdAccount).filter(GoogleAdAccount.user_id == user_id)
    if account_id:
        query = query.filter(GoogleAdAccount.id == account_id)
    
    result = await db.execute(query)
    accounts = result.scalars().all()
    
    if not accounts:
        return {"campaigns": [], "message": "No Google Ads accounts linked"}
    
    account_ids = [acc.id for acc in accounts]
    
    # Fetch campaigns for all user's accounts
    result = await db.execute(
        select(GoogleCampaign)
        .filter(GoogleCampaign.ad_account_id.in_(account_ids))
        .order_by(GoogleCampaign.name)
    )
    campaigns = result.scalars().all()
    
    return {
        "campaigns": [
            {
                "id": c.id,
                "campaign_id": c.campaign_id,
                "name": c.name,
                "status": c.status,
                "campaign_type": c.campaign_type,
                "bidding_strategy": c.bidding_strategy,
                "daily_budget": float(c.daily_budget) if c.daily_budget else 0,
                "ad_account_id": c.ad_account_id,
            }
            for c in campaigns
        ],
        "total": len(campaigns),
    }


# =============================================================================
# CAMPAIGN DETAILS + METRICS
# =============================================================================

@router.get("/{campaign_db_id}")
async def get_google_campaign_details(
    campaign_db_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_db),
):
    """
    GET /api/google/campaigns/{id}
    Get campaign details + daily performance metrics.
    """
    campaign = await db.get(GoogleCampaign, campaign_db_id)
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")
    
    # Verify ownership
    account = await db.get(GoogleAdAccount, campaign.ad_account_id)
    if not account or account.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied")
    
    # Fetch daily metrics
    result = await db.execute(
        select(GoogleCampaignDaily)
        .filter(GoogleCampaignDaily.campaign_id == campaign.id)
        .order_by(GoogleCampaignDaily.date.desc())
        .limit(30)
    )
    daily_metrics = result.scalars().all()
    
    # Fetch ad groups
    result = await db.execute(
        select(GoogleAdGroup)
        .filter(GoogleAdGroup.campaign_id == campaign.id)
    )
    ad_groups = result.scalars().all()
    
    return {
        "campaign": {
            "id": campaign.id,
            "campaign_id": campaign.campaign_id,
            "name": campaign.name,
            "status": campaign.status,
            "campaign_type": campaign.campaign_type,
            "bidding_strategy": campaign.bidding_strategy,
            "daily_budget": float(campaign.daily_budget) if campaign.daily_budget else 0,
        },
        "daily_metrics": [
            {
                "date": str(m.date),
                "cost": float(m.cost) if m.cost else 0,
                "impressions": m.impressions or 0,
                "clicks": m.clicks or 0,
                "conversions": m.conversions or 0,
                "conversion_value": float(m.conversion_value) if m.conversion_value else 0,
                "ctr": m.ctr or 0,
                "average_cpc": float(m.average_cpc) if m.average_cpc else 0,
                "roas": m.roas or 0,
                "quality_score": m.average_quality_score,
                "impression_share": m.search_impression_share,
            }
            for m in daily_metrics
        ],
        "ad_groups": [
            {
                "id": ag.id,
                "ad_group_id": ag.ad_group_id,
                "name": ag.name,
                "status": ag.status,
            }
            for ag in ad_groups
        ],
    }


# =============================================================================
# SYNC DATA FROM GOOGLE
# =============================================================================

@router.post("/sync")
async def sync_google_campaigns(
    account_id: int = Query(..., description="Internal Google Ad Account ID"),
    full: bool = Query(False, description="Full sync (slower) or fast sync"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_db),
):
    """
    POST /api/google/campaigns/sync?account_id=1&full=false
    Refresh campaign data from Google Ads API.
    """
    account = await db.get(GoogleAdAccount, account_id)
    if not account or account.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied or account not found")
    
    try:
        if full:
            from services.platforms.google.data_sync import google_full_sync
            result = await google_full_sync(db, account_id)
        else:
            from services.platforms.google.data_sync import google_fast_sync
            result = await google_fast_sync(db, account_id)
        
        return {
            "status": "success",
            "sync_type": "full" if full else "fast",
            "result": result,
        }
    except Exception as e:
        log.error(f"Sync failed for account {account_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Sync failed: {str(e)}")


# =============================================================================
# LIST LINKED ACCOUNTS
# =============================================================================

@router.get("/accounts/list")
async def list_google_accounts(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_db),
):
    """
    GET /api/google/campaigns/accounts/list
    List all Google Ads accounts linked to the current user.
    """
    result = await db.execute(
        select(GoogleAdAccount).filter(GoogleAdAccount.user_id == current_user.id)
    )
    accounts = result.scalars().all()
    
    return {
        "accounts": [
            {
                "id": acc.id,
                "google_customer_id": acc.google_customer_id,
                "name": acc.name,
                "status": acc.status,
                "created_at": str(acc.created_at) if acc.created_at else None,
            }
            for acc in accounts
        ]
    }
