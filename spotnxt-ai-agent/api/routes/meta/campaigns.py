from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from datetime import datetime, timedelta

from db.session import get_async_db
from models.meta.campaign import MetaCampaign, CampaignDailySummary
from services.meta.meta_api import MetaAdsService
from services.meta.campaign_data import upsert_campaign_daily_summary
from models.meta.ad_accounts import MetaAdAccount # Ensure this is imported at the top!

router = APIRouter()

@router.post("/campaigns/{campaign_id}/refresh")
async def refresh_campaign_live(campaign_id: str, db: AsyncSession = Depends(get_async_db)):
    
    # 1. Get the Campaign from DB (we need the Internal ID and Access Token)
    # Assuming your MetaCampaign model stores the FB ID in 'fb_campaign_id'
    result = await db.execute(select(MetaCampaign).where(MetaCampaign.fb_campaign_id == campaign_id))
    campaign = result.scalar_one_or_none()
    
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")

    # 2. Check Rate Limit (Don't spam Meta API if updated < 5 mins ago)
    # ... (Add the check logic discussed in previous turn here) ...

# Fetch the ad account to get the access token
    ad_acct_result = await db.execute(select(MetaAdAccount).where(MetaAdAccount.id == campaign.ad_account_id))
    ad_account = ad_acct_result.scalar_one_or_none()

    if not ad_account or not ad_account.access_token:
        raise HTTPException(status_code=400, detail="Ad account or access token missing")

    # 3. Fetch Live Data
    service = MetaAdsService()
    
    # PASS THE TOKEN EXPLICITLY HERE 👇
    live_data = await service.get_realtime_campaign_insight(
        campaign_id=campaign.fb_campaign_id,
        access_token=ad_account.access_token 
    )

    # 4. Upsert to DB
    await upsert_campaign_daily_summary(db, campaign.id, live_data)

    # 5. Return Success
    return {"status": "updated", "latest_spend": live_data.get("spend")}