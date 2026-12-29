# api/routes/google/google_campaign_routes.py
"""
Google Ads Campaign Management Endpoints.

GET  /api/google/campaigns             — List all Google campaigns
GET  /api/google/campaigns/{id}        — Get campaign details + metrics
POST /api/google/campaigns/sync        — Refresh data from Google API
GET  /api/google/accounts              — List user's linked Google Ads accounts
POST /api/google/accounts/disconnect   — Unlink a Google Ads account
"""

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import select

from db.session import get_db
from models.user import User
from models.google.google_ad_account import GoogleAdAccount
from models.google.google_campaign import GoogleCampaign
from models.google.google_ad_group import GoogleAdGroup
from models.google.google_ads import GoogleAd
from models.google.google_campaign_daily import GoogleCampaignDaily
from api.routes.auth import get_current_user

from services.platforms.google.auth import build_google_ads_client
from services.platforms.google.api import GoogleAdsApiService
from services.platforms.google.data_sync import GoogleDataSyncService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/google", tags=["Google Ads Campaigns"])

_api_service = GoogleAdsApiService()
_sync_service = GoogleDataSyncService()


# -----------------------------------------------------------
# ACCOUNTS
# -----------------------------------------------------------

@router.get("/accounts")
def list_linked_accounts(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List all Google Ads accounts linked to the current user."""
    accounts = db.query(GoogleAdAccount).filter(
        GoogleAdAccount.user_id == current_user.id,
        GoogleAdAccount.status == "ACTIVE",
    ).all()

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


@router.post("/accounts/{account_id}/disconnect")
def disconnect_account(
    account_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Unlink a Google Ads account from the current user."""
    account = db.query(GoogleAdAccount).filter(
        GoogleAdAccount.id == account_id,
        GoogleAdAccount.user_id == current_user.id,
    ).first()

    if not account:
        raise HTTPException(status_code=404, detail="Google Ads account not found")

    account.status = "DISCONNECTED"
    db.commit()

    return {"status": "success", "message": f"Account {account.google_customer_id} disconnected"}


# -----------------------------------------------------------
# CAMPAIGNS — LIST & DETAILS
# -----------------------------------------------------------

@router.get("/campaigns")
def list_campaigns(
    account_id: Optional[int] = Query(None, description="Filter by linked account DB ID"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    List all Google Ads campaigns for the current user.
    Optionally filter by a specific linked account.
    """
    # Build query
    query = db.query(GoogleCampaign).join(GoogleAdAccount).filter(
        GoogleAdAccount.user_id == current_user.id,
        GoogleAdAccount.status == "ACTIVE",
    )

    if account_id:
        query = query.filter(GoogleCampaign.ad_account_id == account_id)

    campaigns = query.all()

    return {
        "campaigns": [
            {
                "id": c.id,
                "campaign_id": c.campaign_id,
                "name": c.name,
                "status": c.status,
                "campaign_type": c.campaign_type,
                "bidding_strategy": c.bidding_strategy,
                "daily_budget": float(c.daily_budget) if c.daily_budget else None,
                "start_time": str(c.start_time) if c.start_time else None,
                "end_time": str(c.end_time) if c.end_time else None,
            }
            for c in campaigns
        ]
    }


@router.get("/campaigns/{campaign_db_id}")
def get_campaign_details(
    campaign_db_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Get detailed info for a specific Google campaign, including
    ad groups, ads, and daily performance metrics.
    """
    # Verify ownership
    campaign = db.query(GoogleCampaign).join(GoogleAdAccount).filter(
        GoogleCampaign.id == campaign_db_id,
        GoogleAdAccount.user_id == current_user.id,
    ).first()

    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")

    # Fetch ad groups
    ad_groups = db.query(GoogleAdGroup).filter(
        GoogleAdGroup.campaign_id == campaign.id
    ).all()

    # Fetch ads for each ad group
    ad_group_data = []
    for ag in ad_groups:
        ads = db.query(GoogleAd).filter(GoogleAd.ad_group_id == ag.id).all()
        ad_group_data.append({
            "id": ag.id,
            "ad_group_id": ag.ad_group_id,
            "name": ag.name,
            "status": ag.status,
            "cpc_bid": ag.cpc_bid_micros / 1_000_000 if ag.cpc_bid_micros else None,
            "ads": [
                {
                    "id": ad.id,
                    "ad_id": ad.ad_id,
                    "status": ad.status,
                    "ad_type": ad.ad_type,
                    "headlines": ad.headlines,
                    "descriptions": ad.descriptions,
                    "final_urls": ad.final_urls,
                }
                for ad in ads
            ]
        })

    # Fetch daily metrics (last 30 days)
    daily = db.query(GoogleCampaignDaily).filter(
        GoogleCampaignDaily.campaign_id == campaign.id
    ).order_by(GoogleCampaignDaily.date.desc()).limit(30).all()

    return {
        "campaign": {
            "id": campaign.id,
            "campaign_id": campaign.campaign_id,
            "name": campaign.name,
            "status": campaign.status,
            "campaign_type": campaign.campaign_type,
            "bidding_strategy": campaign.bidding_strategy,
            "daily_budget": float(campaign.daily_budget) if campaign.daily_budget else None,
        },
        "ad_groups": ad_group_data,
        "daily_metrics": [
            {
                "date": str(d.date),
                "spend": float(d.cost) if d.cost else 0,
                "impressions": d.impressions or 0,
                "clicks": d.clicks or 0,
                "conversions": float(d.conversions) if d.conversions else 0,
                "conversion_value": float(d.conversion_value) if d.conversion_value else 0,
                "ctr": d.ctr or 0,
                "cpc": float(d.average_cpc) if d.average_cpc else 0,
                "roas": d.roas or 0,
                "quality_score": d.average_quality_score,
                "impression_share": d.search_impression_share,
            }
            for d in daily
        ]
    }


# -----------------------------------------------------------
# DATA SYNC
# -----------------------------------------------------------

@router.post("/campaigns/sync")
async def sync_google_data(
    account_id: int = Query(..., description="DB ID of the linked Google Ads account"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Trigger a full data sync from Google Ads API to local database.
    Pulls campaigns, ad groups, ads, and daily metrics.
    """
    # Verify ownership
    account = db.query(GoogleAdAccount).filter(
        GoogleAdAccount.id == account_id,
        GoogleAdAccount.user_id == current_user.id,
        GoogleAdAccount.status == "ACTIVE",
    ).first()

    if not account:
        raise HTTPException(status_code=404, detail="Google Ads account not found")

    if not account.oauth_refresh_token:
        raise HTTPException(status_code=400, detail="Account has no refresh token. Please re-link.")

    # Run sync
    result = await _sync_service.sync_account(db, account, days_back=30)

    if result.get("status") == "error":
        raise HTTPException(status_code=500, detail=result.get("message", "Sync failed"))

    return result


# -----------------------------------------------------------
# QUALITY SCORE & SEARCH TERMS (Google-specific)
# -----------------------------------------------------------

@router.get("/quality-scores")
def get_quality_scores(
    account_id: int = Query(..., description="DB ID of the linked Google Ads account"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Fetch Quality Score breakdown for all keywords in the account."""
    account = db.query(GoogleAdAccount).filter(
        GoogleAdAccount.id == account_id,
        GoogleAdAccount.user_id == current_user.id,
    ).first()

    if not account:
        raise HTTPException(status_code=404, detail="Google Ads account not found")

    client = build_google_ads_client(
        refresh_token=account.oauth_refresh_token,
        customer_id=account.google_customer_id,
        login_customer_id=account.manager_customer_id,
    )

    keywords = _api_service.get_keyword_quality_scores(
        client, account.google_customer_id.replace("-", "")
    )

    return {"keywords": keywords, "total": len(keywords)}


@router.get("/search-terms")
def get_search_terms(
    account_id: int = Query(..., description="DB ID of the linked Google Ads account"),
    days_back: int = Query(30, description="Number of days to look back"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Fetch Search Terms report — actual queries that triggered your ads."""
    account = db.query(GoogleAdAccount).filter(
        GoogleAdAccount.id == account_id,
        GoogleAdAccount.user_id == current_user.id,
    ).first()

    if not account:
        raise HTTPException(status_code=404, detail="Google Ads account not found")

    client = build_google_ads_client(
        refresh_token=account.oauth_refresh_token,
        customer_id=account.google_customer_id,
        login_customer_id=account.manager_customer_id,
    )

    terms = _api_service.get_search_terms(
        client, account.google_customer_id.replace("-", ""), days_back
    )

    return {"search_terms": terms, "total": len(terms)}
