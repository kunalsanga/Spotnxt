# services/platforms/google/data_sync.py
"""
Google Ads Data Sync Service (Scenario C)

Downloads campaign, ad group, and ad data from Google Ads API and
stores it in our database tables (google_campaigns, google_ad_groups, google_ads).

Mirrors the pattern of services/meta/campaign_data.py but for Google.
"""

import logging
from typing import Any, Dict, List, Optional
from datetime import date, datetime

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy import select

from models.google.google_ad_account import GoogleAdAccount
from models.google.google_campaign import GoogleCampaign
from models.google.google_ad_group import GoogleAdGroup
from models.google.google_ads import GoogleAd
from models.google.google_campaign_daily import GoogleCampaignDaily

from services.platforms.google.api import GoogleAdsApiClient
from services.platforms.google.auth import refresh_access_token

log = logging.getLogger("google_data_sync")


# =============================================================================
# TOKEN HELPER
# =============================================================================

async def _get_valid_access_token(db: AsyncSession, account: GoogleAdAccount) -> str:
    """
    Get a valid access token for a Google Ad Account.
    Uses the stored refresh_token to get a fresh access_token.
    """
    if not account.oauth_refresh_token:
        raise ValueError(f"No refresh token for Google account {account.google_customer_id}")
    
    return refresh_access_token(account.oauth_refresh_token)


# =============================================================================
# FAST SYNC — Lightweight, runs at page-load or after OAuth
# =============================================================================

async def google_fast_sync(db: AsyncSession, ad_account_id: int) -> Dict[str, int]:
    """
    Lightweight sync for a SINGLE Google ad account.
    Fetches only campaign names, status, and type (1 API call).
    Completes in ~3 seconds.
    
    Args:
        db: Async database session
        ad_account_id: Internal DB ID of the GoogleAdAccount
        
    Returns:
        {"campaigns": N} — number of campaigns synced
    """
    log.info(f"[GOOGLE FAST SYNC] Starting for ad_account_id={ad_account_id}")
    
    account = await db.get(GoogleAdAccount, ad_account_id)
    if not account:
        log.warning(f"[GOOGLE FAST SYNC] Account {ad_account_id} not found")
        return {"campaigns": 0}
    
    try:
        access_token = await _get_valid_access_token(db, account)
    except Exception as e:
        log.error(f"[GOOGLE FAST SYNC] Token error: {e}")
        return {"campaigns": 0}
    
    api = GoogleAdsApiClient(
        developer_token=account.developer_token,
    )
    
    try:
        # Fetch campaigns
        campaigns_data = api.fetch_campaigns(
            customer_id=account.google_customer_id,
            access_token=access_token,
        )
        
        if not campaigns_data:
            log.info(f"[GOOGLE FAST SYNC] 0 campaigns returned for {account.google_customer_id}")
            return {"campaigns": 0}
        
        # Upsert campaigns
        campaign_rows = []
        for camp in campaigns_data:
            campaign_rows.append({
                "campaign_id": str(camp.get("campaign_id", "")),
                "ad_account_id": ad_account_id,
                "name": camp.get("name", ""),
                "status": camp.get("status", "UNKNOWN"),
                "campaign_type": camp.get("campaign_type", "UNKNOWN"),
                "bidding_strategy": camp.get("bidding_strategy", ""),
                "daily_budget": camp.get("daily_budget", 0),
            })
        
        if campaign_rows:
            stmt = pg_insert(GoogleCampaign).values(campaign_rows)
            stmt = stmt.on_conflict_do_update(
                index_elements=["campaign_id"],
                set_={
                    "name": stmt.excluded.name,
                    "status": stmt.excluded.status,
                    "campaign_type": stmt.excluded.campaign_type,
                    "bidding_strategy": stmt.excluded.bidding_strategy,
                    "daily_budget": stmt.excluded.daily_budget,
                    "ad_account_id": stmt.excluded.ad_account_id,
                }
            )
            await db.execute(stmt)
            await db.commit()
            log.info(f"[GOOGLE FAST SYNC] {len(campaign_rows)} campaigns upserted")
        
        return {"campaigns": len(campaign_rows)}
        
    except Exception as e:
        log.error(f"[GOOGLE FAST SYNC] Failed: {e}", exc_info=True)
        await db.rollback()
        return {"campaigns": 0, "error": str(e)}


# =============================================================================
# FULL SYNC — Comprehensive data pull
# =============================================================================

async def google_full_sync(db: AsyncSession, ad_account_id: int) -> Dict[str, int]:
    """
    Full sync: Fetch campaigns, ad groups, ads, and daily metrics.
    Takes 1–5 minutes depending on account size.
    
    Args:
        db: Async database session
        ad_account_id: Internal DB ID of the GoogleAdAccount
    """
    log.info(f"[GOOGLE FULL SYNC] Starting for ad_account_id={ad_account_id}")
    
    account = await db.get(GoogleAdAccount, ad_account_id)
    if not account:
        raise FileNotFoundError(f"Google Ad Account {ad_account_id} not found")
    
    try:
        access_token = await _get_valid_access_token(db, account)
    except Exception as e:
        log.error(f"[GOOGLE FULL SYNC] Token error: {e}")
        raise
    
    api = GoogleAdsApiClient(developer_token=account.developer_token)
    customer_id = account.google_customer_id
    
    counts = {"campaigns": 0, "ad_groups": 0, "ads": 0, "metrics": 0}
    
    try:
        # ── STEP 1: Sync Campaigns ─────────────────────────────────────
        campaigns_data = api.fetch_campaigns(customer_id, access_token)
        
        if campaigns_data:
            campaign_rows = [{
                "campaign_id": str(c["campaign_id"]),
                "ad_account_id": ad_account_id,
                "name": c.get("name", ""),
                "status": c.get("status", ""),
                "campaign_type": c.get("campaign_type", ""),
                "bidding_strategy": c.get("bidding_strategy", ""),
                "daily_budget": c.get("daily_budget", 0),
            } for c in campaigns_data]
            
            stmt = pg_insert(GoogleCampaign).values(campaign_rows)
            stmt = stmt.on_conflict_do_update(
                index_elements=["campaign_id"],
                set_={
                    "name": stmt.excluded.name,
                    "status": stmt.excluded.status,
                    "campaign_type": stmt.excluded.campaign_type,
                    "bidding_strategy": stmt.excluded.bidding_strategy,
                    "daily_budget": stmt.excluded.daily_budget,
                }
            )
            await db.execute(stmt)
            await db.commit()
            counts["campaigns"] = len(campaign_rows)
        
        # Build campaign_id → internal DB id map
        result = await db.execute(
            select(GoogleCampaign.id, GoogleCampaign.campaign_id)
            .filter(GoogleCampaign.ad_account_id == ad_account_id)
        )
        campaign_id_map = {row.campaign_id: row.id for row in result}
        
        # ── STEP 2: Sync Ad Groups ────────────────────────────────────
        ad_groups_data = api.fetch_ad_groups(customer_id, access_token)
        
        if ad_groups_data:
            ad_group_rows = []
            for ag in ad_groups_data:
                internal_camp_id = campaign_id_map.get(str(ag.get("campaign_id", "")))
                if not internal_camp_id:
                    continue
                ad_group_rows.append({
                    "ad_group_id": str(ag["ad_group_id"]),
                    "campaign_id": internal_camp_id,
                    "name": ag.get("name", ""),
                    "status": ag.get("status", ""),
                    "cpc_bid_micros": ag.get("cpc_bid_micros", 0),
                })
            
            if ad_group_rows:
                stmt = pg_insert(GoogleAdGroup).values(ad_group_rows)
                stmt = stmt.on_conflict_do_update(
                    index_elements=["ad_group_id"],
                    set_={
                        "name": stmt.excluded.name,
                        "status": stmt.excluded.status,
                        "cpc_bid_micros": stmt.excluded.cpc_bid_micros,
                    }
                )
                await db.execute(stmt)
                await db.commit()
                counts["ad_groups"] = len(ad_group_rows)
        
        # Build ad_group_id → internal DB id map
        result = await db.execute(
            select(GoogleAdGroup.id, GoogleAdGroup.ad_group_id)
            .filter(GoogleAdGroup.campaign_id.in_(list(campaign_id_map.values())))
        )
        ad_group_id_map = {row.ad_group_id: row.id for row in result}
        
        # ── STEP 3: Sync Ads ──────────────────────────────────────────
        ads_data = api.fetch_ads(customer_id, access_token)
        
        if ads_data:
            ad_rows = []
            for ad in ads_data:
                internal_ag_id = ad_group_id_map.get(str(ad.get("ad_group_id", "")))
                if not internal_ag_id:
                    continue
                ad_rows.append({
                    "ad_id": str(ad["ad_id"]),
                    "ad_group_id": internal_ag_id,
                    "status": ad.get("status", ""),
                    "ad_type": ad.get("ad_type", "RESPONSIVE_SEARCH_AD"),
                    "headlines": ad.get("headlines", []),
                    "descriptions": ad.get("descriptions", []),
                    "final_urls": ad.get("final_urls", []),
                })
            
            if ad_rows:
                stmt = pg_insert(GoogleAd).values(ad_rows)
                stmt = stmt.on_conflict_do_update(
                    index_elements=["ad_id"],
                    set_={
                        "status": stmt.excluded.status,
                        "ad_type": stmt.excluded.ad_type,
                        "headlines": stmt.excluded.headlines,
                        "descriptions": stmt.excluded.descriptions,
                        "final_urls": stmt.excluded.final_urls,
                    }
                )
                await db.execute(stmt)
                await db.commit()
                counts["ads"] = len(ad_rows)
        
        # ── STEP 4: Sync Daily Metrics ────────────────────────────────
        metrics_data = api.fetch_campaign_metrics(customer_id, access_token)
        
        if metrics_data:
            metric_rows = []
            for m in metrics_data:
                internal_camp_id = campaign_id_map.get(str(m.get("campaign_id", "")))
                if not internal_camp_id:
                    continue
                
                cost_micros = int(m.get("cost_micros", 0))
                cost = cost_micros / 1_000_000
                conversions = float(m.get("conversions", 0))
                conversion_value = float(m.get("conversions_value", 0))
                impressions = int(m.get("impressions", 0))
                clicks = int(m.get("clicks", 0))
                
                metric_rows.append({
                    "campaign_id": internal_camp_id,
                    "date": m.get("date", str(date.today())),
                    "cost": cost,
                    "impressions": impressions,
                    "clicks": clicks,
                    "conversions": conversions,
                    "conversion_value": conversion_value,
                    "ctr": float(m.get("ctr", 0)),
                    "average_cpc": int(m.get("average_cpc", 0)) / 1_000_000 if m.get("average_cpc") else 0,
                    "cost_per_conversion": (cost / conversions) if conversions > 0 else 0,
                    "roas": (conversion_value / cost) if cost > 0 else 0,
                    "search_impression_share": m.get("search_impression_share"),
                })
            
            if metric_rows:
                stmt = pg_insert(GoogleCampaignDaily).values(metric_rows)
                stmt = stmt.on_conflict_do_update(
                    constraint="_google_campaign_date_summary_uc",
                    set_={
                        "cost": stmt.excluded.cost,
                        "impressions": stmt.excluded.impressions,
                        "clicks": stmt.excluded.clicks,
                        "conversions": stmt.excluded.conversions,
                        "conversion_value": stmt.excluded.conversion_value,
                        "ctr": stmt.excluded.ctr,
                        "average_cpc": stmt.excluded.average_cpc,
                        "cost_per_conversion": stmt.excluded.cost_per_conversion,
                        "roas": stmt.excluded.roas,
                        "search_impression_share": stmt.excluded.search_impression_share,
                    }
                )
                await db.execute(stmt)
                await db.commit()
                counts["metrics"] = len(metric_rows)
        
        log.info(
            f"[GOOGLE FULL SYNC] ✅ Complete for {customer_id}: "
            f"{counts['campaigns']} campaigns, {counts['ad_groups']} ad groups, "
            f"{counts['ads']} ads, {counts['metrics']} metric rows"
        )
        return counts
        
    except Exception as e:
        log.error(f"[GOOGLE FULL SYNC] Failed for {customer_id}: {e}", exc_info=True)
        await db.rollback()
        raise
