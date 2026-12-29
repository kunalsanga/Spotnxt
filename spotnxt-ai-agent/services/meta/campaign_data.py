# /services/campaign_data.py

import asyncio
import httpx
import logging
import traceback
from typing import List, Dict, Any, Optional
from datetime import date, datetime
from dateutil import parser as date_parser


from sqlalchemy.orm import Session
from sqlalchemy.orm import joinedload
from sqlalchemy import JSON, func, update, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from db.session import AsyncSessionLocal


# --- Import models ---
from models.meta.ads import MetaAd, AdDailySummary
from models.meta.campaign import MetaCampaign, CampaignDailySummary, CampaignBreakdownInsights
from models.meta.ad_set import MetaAdSet
from models.meta.ad_set_daily_summary import AdSetDailySummary
from models.meta.ad_accounts import MetaAdAccount
from models.meta.audience_demographics import AudienceDemographics


from sqlalchemy.dialects.postgresql import insert
from models.meta.campaign import CampaignDailySummary
    
from services.meta.meta_api import MetaAdsService, MetaAPIError
from utils.audit_logger import get_audit_logger

logger = logging.getLogger(__name__)
meta_service = MetaAdsService()


async def upsert_campaign_daily_summary(db: AsyncSession, campaign_id: int, insight_data: dict):
    """
    Updates the 'Today' row for this campaign in the database.
    """
    if not insight_data:
        return

    # 1. Parse metrics (reuse your helpers _extract_conversions etc if available)
    spend = float(insight_data.get("spend", 0))
    impressions = int(insight_data.get("impressions", 0))
    clicks = int(insight_data.get("clicks", 0))
    
    # 2. Prepare the Upsert Statement
    stmt = insert(CampaignDailySummary).values(
        campaign_id=campaign_id,  # This must be your DB Internal ID, not FB ID
        date=datetime.utcnow().date(),
        spend=spend,
        impressions=impressions,
        clicks=clicks,
        # ... map other fields (ctr, cpc, etc) ...
    )

    # 3. The "On Conflict" Clause
    stmt = stmt.on_conflict_do_update(
        index_elements=['campaign_id', 'date'], # Ensure you have a unique constraint on these 2 columns in DB
        set_={
            "spend": stmt.excluded.spend,
            "impressions": stmt.excluded.impressions,
            "clicks": stmt.excluded.clicks,
        }
    )

    await db.execute(stmt)
    await db.commit()


async def upsert_audience_demographics(db: AsyncSession, demographics_data: Dict[str, Any]):
    """
    Saves demographics breakdown data to the audience_demographics table.
    Expected demographics_data format:
    {
      "campaign": { campaign_id: { breakdown: [rows] } },
      "adset":    { adset_id:    { ... } },
      "ad":       { ad_id:       { ... } },
    }
    """
    if not demographics_data:
        return

    records = []
    today = datetime.utcnow().date()

    for level, entities in demographics_data.items():
        if level not in ["campaign", "adset", "ad"]:
            continue
            
        for entity_id, breakdowns in entities.items():
            for bd_type, rows in breakdowns.items():
                for row in rows:
                    insight_date_str = row.get("date_start")
                    if insight_date_str:
                        try:
                            insight_date = datetime.strptime(insight_date_str, "%Y-%m-%d").date()
                        except (ValueError, TypeError):
                            insight_date = today
                    else:
                        insight_date = today

                    # Prep fields based on level
                    record = {
                        "date": insight_date,
                        "level": level,
                        "campaign_id": entity_id if level == "campaign" else None,
                        "adset_id": entity_id if level == "adset" else None,
                        "ad_id": entity_id if level == "ad" else None,
                        "breakdown_type": bd_type,
                        "breakdown_value": row.get(bd_type, "unknown"),
                        "spend": float(row.get("spend", 0)),
                        "impressions": int(row.get("impressions", 0)),
                        "clicks": int(row.get("clicks", 0)),
                        "reach": int(row.get("reach", 0)),
                        "ctr": float(row.get("ctr", 0)),
                    }
                    records.append(record)

    if records:
        logger.info(f"[DB] Bulk inserting {len(records)} demographics records...")
        
        # We'll use on_conflict_do_nothing or update if we had a unique constraint.
        # For now, to keep it simple and avoid duplicates on the same day/entity/breakdown, 
        # we'll just insert. The 'get_audience_demographics_from_db' will handle 
        # deduplication by taking the most recent 'last_updated' for each group.
        try:
            stmt = insert(AudienceDemographics).values(records)
            await db.execute(stmt)
            await db.commit()
            
            logger.info(f"[DB] ✅ Successfully inserted {len(records)} demographics records.")
            
            # Stylized Audit Log
            audit_logger = get_audit_logger()
            if audit_logger:
                if records:
                    audit_logger.log_status_checkpoint(
                        "Demographic Details", 
                        success=True, 
                        message=f"Successfully added {len(records)} demographic breakdown records to database"
                    )
                else:
                    # Input data was provided but no valid records were parsed (or API returned empty details)
                    audit_logger.log_status_checkpoint(
                        "Demographic Details", 
                        success=True, 
                        message="Fetched demographics data but found 0 valid breakdown records for current entities."
                    )
        except Exception as e:
            logger.error(f"[DB] ❌ Failed to insert demographics: {e}")
            audit_logger = get_audit_logger()
            if audit_logger:
                audit_logger.log_status_checkpoint(
                    "Demographic Details", 
                    success=False, 
                    message=f"Persistence failed: {str(e)}"
                )
            raise

async def get_audience_demographics_from_db(
    db: AsyncSession, 
    campaign_ids: List[str], 
    adset_ids: List[str], 
    ad_ids: List[str]
) -> Dict[str, Dict[str, Dict[str, List[Dict[str, Any]]]]]:
    """
    Reads demographics data from the database and formats it for the Audit response.
    Returns: { 
        "campaign": { id: { breakdown: [rows] } },
        "adset": { id: { ... } },
        "ad": { id: { ... } } 
    }
    """
    from sqlalchemy import select, and_, or_
    
    # We'll fetch for all provided IDs
    filters = []
    if campaign_ids: filters.append(AudienceDemographics.campaign_id.in_(campaign_ids))
    if adset_ids:    filters.append(AudienceDemographics.adset_id.in_(adset_ids))
    if ad_ids:       filters.append(AudienceDemographics.ad_id.in_(ad_ids))
    
    if not filters:
        return {"campaign": {}, "adset": {}, "ad": {}}
        
    query = select(AudienceDemographics).where(or_(*filters)).order_by(AudienceDemographics.last_updated.desc())
    
    result = await db.execute(query)
    rows = result.scalars().all()
    
    output = {"campaign": {}, "adset": {}, "ad": {}}
    
    # track what we've seen to only take the "freshest" data for each breakdown type/value
    seen = set() # (level, entity_id, breakdown_type, breakdown_value)

    for r in rows:
        level = r.level
        entity_id = r.campaign_id if level == "campaign" else (r.adset_id if level == "adset" else r.ad_id)
        
        if not entity_id: continue
        
        key = (level, entity_id, r.breakdown_type, r.breakdown_value)
        if key in seen:
            continue
        seen.add(key)
        
        output[level].setdefault(entity_id, {})
        output[level][entity_id].setdefault(r.breakdown_type, [])
        
        output[level][entity_id][r.breakdown_type].append({
            r.breakdown_type: r.breakdown_value,
            "impressions": r.impressions,
            "clicks": r.clicks,
            "spend": float(r.spend or 0),
            "reach": r.reach,
            "ctr": r.ctr,
            "date_start": r.date.isoformat() if r.date else None
        })
        
    return output
    
    
# --- "Million Dollar" Logic Helpers (Unchanged) ---
def _parse_conversion_from_actions(actions: List[Dict[str, str]]) -> int:
    """
    Parses the 'actions' list to find the primary *count* of conversions.
    """
    if not actions: 
        return 0
    
    PRIORITY_ACTIONS = [
        'purchase', 'offsite_conversion.fb_pixel_purchase',
        'lead', 'offsite_conversion.fb_pixel_lead',
        'complete_registration', 'offsite_conversion.fb_pixel_complete_registration',
        'add_to_cart', 'offsite_conversion.fb_pixel_add_to_cart',
    ]
    
    try:
        # Ensure value is converted to float first, then int, to handle "0.00"
        action_map = {item['action_type']: int(float(item['value'])) for item in actions if 'value' in item}
    except (ValueError, TypeError, KeyError):
        logger.warning("Could not parse action value to int.")
        return 0

    for action_name in PRIORITY_ACTIONS:
        if action_name in action_map:
            return action_map[action_name]
            
    return 0

def campaign_to_dict(campaign):

    return {
        "id": campaign.id,
        "name": campaign.name,
        "budget_optimization_type": campaign.budget_optimization_type,
        "ad_sets": [
            {
                "id": adset.id,
                "name": adset.name,
                "budget_value": adset.budget_value,
                "daily_summaries": [
                    {
                        "spend": d.spend,
                        "conversions": d.conversions,
                        "revenue": d.revenue,
                        "clicks": d.clicks,
                    }
                    for d in adset.daily_summaries
                ],
            }
            for adset in campaign.ad_sets
        ],
    }

def _parse_revenue_from_actions(actions: List[Dict[str, str]]) -> float:
    """
    Parses the 'actions' list to find the total 'purchase' *value* (revenue).
    """
    if not actions: 
        return 0.0
    
    REVENUE_ACTIONS = [
        'purchase', 
        'offsite_conversion.fb_pixel_purchase'
    ]
    
    try:
        action_map = {item['action_type']: float(item['value']) for item in actions if 'value' in item}
    except (ValueError, TypeError, KeyError):
        logger.warning("Could not parse action value to float.")
        return 0.0
    
    for action_name in REVENUE_ACTIONS:
        if action_name in action_map:
            return action_map[action_name]
            
    return 0.0
# --- End of Helper Functions ---


async def get_campaign_data_with_fallback(db: AsyncSession, ad_account_id: int) -> List[MetaCampaign]:
    """
    Orchestrates fetching all campaign data, including daily summaries,
    breakdowns, AND AD SETS.
    """
    try:
        logger.info(f"Sync Step 1: Syncing Daily Summaries for ad_account_id: {ad_account_id}")
        await _sync_daily_summary_to_db(db, ad_account_id)
        logger.info(f"Sync Step 1: Daily Summaries sync successful.")
        
        logger.info(f"Sync Step 2: Syncing Breakdown Insights for ad_account_id: {ad_account_id}")
        await _sync_breakdown_insights_to_db(db, ad_account_id)
        logger.info(f"Sync Step 2: Breakdown Insights sync successful.")

        logger.info(f"Sync Step 3: Syncing Ad Sets for ad_account_id: {ad_account_id}")
        await _sync_ad_sets_to_db(db, ad_account_id)
        logger.info(f"Sync Step 3: Ad Sets sync successful.")
        # 🔥 ADD THESE
        await _sync_adset_daily_summary_to_db(db, ad_account_id)
        await _sync_ad_daily_summary_to_db(db, ad_account_id)    
        
        ad_account = await db.get(MetaAdAccount, ad_account_id)
        if ad_account:
            ad_account.updated_at = func.now()
            db.add(ad_account)
        
        await db.commit()
        
    except Exception as e:
        error_details = traceback.format_exc()
        logger.error(
            f"CRITICAL BACKGROUND SYNC FAILED for ad_account_id: {ad_account_id}\n"
            f"Error: {e}\n"
            f"Full Traceback: {error_details}"
        )
        logger.warning("Rolling back database session due to sync failure.")
        await db.rollback()
        
    # Always return data from the DB, even if sync failed
    return await _get_campaigns_from_db(db, ad_account_id)


async def run_background_sync(ad_account_id: int):
    """
    Full sync wrapper with its own async DB session.
    Fetches all campaign data, insights, breakdowns, ad sets, and ads.
    Takes 1–15 minutes depending on account size — runs quietly in background.
    
    Imported and used by:
    - auth.py (triggered after Meta OAuth, once per account)
    - ads.py (legacy; now replaced by run_fast_sync on page-load)
    """
    logger.info(f"[FULL SYNC] Starting for ad_account_id={ad_account_id}")
    async with AsyncSessionLocal() as db:
        try:
            await get_campaign_data_with_fallback(db=db, ad_account_id=ad_account_id)
        except Exception as e:
            logger.error(
                f"[FULL SYNC] Failed for ad_account_id={ad_account_id}: {e}",
                exc_info=True
            )
    logger.info(f"[FULL SYNC] Completed for ad_account_id={ad_account_id}")




# ==============================================================================
# FAST SYNC — Lightweight, runs at OAuth connection time or page-load fallback
# Only fetches campaign names/status/objective. 1 API call. ~3 seconds.
# ==============================================================================

async def run_fast_sync(ad_account_id: int, start_date: str = None, end_date: str = None):
    """
    Lightweight sync for a SINGLE ad account.
    Fetches only campaign names, status, and objective (1 Meta API call).
    Completes in ~3 seconds — safe to run right after OAuth redirect.
    
    Called by:
    - meta_callback (after OAuth) for each account
    - list_campaigns_for_account (page visit) when DB is empty
    """
    logger.info(f"[FAST SYNC] Starting for ad_account_id={ad_account_id}")
    async with AsyncSessionLocal() as db:
        try:
            ad_account = await db.get(MetaAdAccount, ad_account_id)
            if not ad_account or not ad_account.access_token:
                logger.warning(f"[FAST SYNC] Account {ad_account_id} not found or missing token.")
                return

            clean_account_id = ad_account.fb_account_id.replace("act_", "")
            token = ad_account.access_token
            from sqlalchemy.dialects.postgresql import insert as pg_insert
            from sqlalchemy import select

            # ── STEP 1: Fetch & upsert CAMPAIGNS (1 API call) ──────────────
            campaigns_data = await meta_service.get_ad_campaigns(
                ad_account_id=clean_account_id,
                access_token=token
            )

            if not campaigns_data:
                logger.info(f"[FAST SYNC] 0 campaigns returned from Meta for account {ad_account.fb_account_id}")
                return

            campaign_rows = [
                {
                    "fb_campaign_id": camp.get("id"),
                    "ad_account_id": ad_account_id,
                    "name": camp.get("name"),
                    "status": camp.get("status"),
                    "objective": camp.get("objective", "UNKNOWN"),
                }
                for camp in campaigns_data
                if all([camp.get("id"), camp.get("name"), camp.get("status")])
            ]

            if campaign_rows:
                stmt = pg_insert(MetaCampaign).values(campaign_rows)
                stmt = stmt.on_conflict_do_update(
                    index_elements=["fb_campaign_id"],
                    set_={
                        "name": stmt.excluded.name,
                        "status": stmt.excluded.status,
                        "objective": stmt.excluded.objective,
                        "ad_account_id": stmt.excluded.ad_account_id,
                    }
                )
                await db.execute(stmt)
                await db.commit()
                logger.info(f"[FAST SYNC] {len(campaign_rows)} campaigns upserted.")

            # Mark any campaigns not returned by Meta as DELETED
            fb_ids_from_meta = {c.get("id") for c in campaigns_data if c.get("id")}
            if fb_ids_from_meta:
                stmt_delete = (
                    update(MetaCampaign)
                    .where(MetaCampaign.ad_account_id == ad_account_id)
                    .where(MetaCampaign.fb_campaign_id.notin_(fb_ids_from_meta))
                    .where(MetaCampaign.status != 'DELETED')
                    .values(status='DELETED')
                )
                await db.execute(stmt_delete)
                await db.commit()

            # Build fb_campaign_id → internal campaign_id map (needed for ad sets FK)
            campaign_ids = [c.get("id") for c in campaigns_data if c.get("id")]
            result = await db.execute(
                select(MetaCampaign.id, MetaCampaign.fb_campaign_id)
                .filter(MetaCampaign.ad_account_id == ad_account_id)
            )
            fb_to_internal_campaign = {row.fb_campaign_id: row.id for row in result}

            # ── STEP 2: Fetch & upsert AD SETS (1 API call, no filter) ─────
            ad_sets_data = await meta_service.get_all_ad_sets_light(
                ad_account_id=clean_account_id,
                access_token=token,
            )

            if ad_sets_data:
                adset_rows = []
                for adset in ad_sets_data:
                    fb_adset_id = adset.get("id")
                    fb_camp_id = adset.get("campaign_id")
                    internal_camp_id = fb_to_internal_campaign.get(fb_camp_id)
                    if not all([fb_adset_id, adset.get("name"), internal_camp_id]):
                        continue
                    budget_type = "DAILY"
                    budget_value_str = adset.get("daily_budget")
                    if not budget_value_str or float(budget_value_str) == 0:
                        budget_type = "LIFETIME"
                        budget_value_str = adset.get("lifetime_budget")
                    
                    budget_value = 0.0
                    if budget_value_str:
                        try:
                            budget_value = float(budget_value_str) / 100.0
                        except ValueError:
                            pass

                    adset_rows.append({
                        "fb_ad_set_id": fb_adset_id,
                        "campaign_id": internal_camp_id,
                        "name": adset.get("name"),
                        "status": adset.get("status"),
                        "budget_type": budget_type,
                        "budget_value": budget_value,
                    })

                if adset_rows:
                    stmt = pg_insert(MetaAdSet).values(adset_rows)
                    stmt = stmt.on_conflict_do_update(
                        index_elements=["fb_ad_set_id"],
                        set_={
                            "name": stmt.excluded.name,
                            "status": stmt.excluded.status,
                            "campaign_id": stmt.excluded.campaign_id,
                            "budget_type": stmt.excluded.budget_type,
                            "budget_value": stmt.excluded.budget_value,
                        }
                    )
                    await db.execute(stmt)
                    await db.commit()
                    logger.info(f"[FAST SYNC] {len(adset_rows)} ad sets upserted.")

                # Build fb_ad_set_id → internal ad_set_id map (needed for ads FK)
                ad_set_ids = [a.get("id") for a in ad_sets_data if a.get("id")]
                result = await db.execute(
                    select(MetaAdSet.id, MetaAdSet.fb_ad_set_id)
                    .filter(MetaAdSet.fb_ad_set_id.in_(ad_set_ids))
                )
                fb_to_internal_adset = {row.fb_ad_set_id: row.id for row in result}

                # ── STEP 3: Fetch & upsert ADS (1 API call, no filter) ────
                ads_data = await meta_service.get_all_ads_light(
                    ad_account_id=clean_account_id,
                    access_token=token,
                )

                if ads_data:
                    ad_rows = []
                    for ad in ads_data:
                        fb_ad_id = ad.get("id")
                        fb_adset_id = ad.get("adset_id")
                        internal_adset_id = fb_to_internal_adset.get(fb_adset_id)
                        if not all([fb_ad_id, ad.get("name"), internal_adset_id]):
                            continue
                        ad_rows.append({
                            "fb_ad_id": fb_ad_id,
                            "ad_set_id": internal_adset_id,
                            "name": ad.get("name"),
                            "status": ad.get("status"),
                        })

                    if ad_rows:
                        stmt = pg_insert(MetaAd).values(ad_rows)
                        stmt = stmt.on_conflict_do_update(
                            index_elements=["fb_ad_id"],
                            set_={
                                "name": stmt.excluded.name,
                                "status": stmt.excluded.status,
                                "ad_set_id": stmt.excluded.ad_set_id,
                            }
                        )
                        await db.execute(stmt)
                        await db.commit()
                        logger.info(f"[FAST SYNC] {len(ad_rows)} ads upserted.")

            # ── STEP 4: Fetch & upsert CAMPAIGN METRICS (1 API call) ───────
            # Gets spend, impressions, etc., for ALL campaigns in one go so the UI
            # immediately has data to show, instead of waiting for full sync.
            insights_data = await meta_service.get_campaign_insights_bulk(
                ad_account_id=clean_account_id,
                access_token=token,
                start_date=start_date,
                end_date=end_date
            )

            if insights_data:
                from datetime import date
                today = date.today()
                insight_rows = []
                
                for ins in insights_data:
                    fb_camp_id = ins.get("campaign_id")
                    internal_camp_id = fb_to_internal_campaign.get(fb_camp_id)
                    if not internal_camp_id:
                        continue
                        
                    insight_date = ins.get("date_start", today)
                        
                    insight_rows.append({
                        "campaign_id": internal_camp_id,
                        "date": insight_date,
                        "spend": float(ins.get("spend", 0)),
                        "impressions": int(ins.get("impressions", 0)),
                        "clicks": int(ins.get("clicks", 0)),
                        "reach": int(ins.get("reach", 0)),
                        "conversions": _parse_conversion_from_actions(ins.get("actions", [])),
                        "ctr": float(ins.get("ctr", 0)),
                        "cpc": float(ins.get("cpc", 0)),
                        "cpm": float(ins.get("cpm", 0)),
                    })

                if insight_rows:
                    from models.meta.campaign import CampaignDailySummary
                    stmt = pg_insert(CampaignDailySummary).values(insight_rows)
                    stmt = stmt.on_conflict_do_update(
                        index_elements=["campaign_id", "date"],
                        set_={
                            "spend": stmt.excluded.spend,
                            "impressions": stmt.excluded.impressions,
                            "clicks": stmt.excluded.clicks,
                            "reach": stmt.excluded.reach,
                            "conversions": stmt.excluded.conversions,
                            "ctr": stmt.excluded.ctr,
                            "cpc": stmt.excluded.cpc,
                            "cpm": stmt.excluded.cpm,
                        }
                    )
                    await db.execute(stmt)
                    await db.commit()
                    logger.info(f"[FAST SYNC] {len(insight_rows)} campaign metrics upserted.")

            # --- STEP 5: Fetch & upsert AD SET and AD METRICS ---
            await _sync_adset_daily_summary_to_db(db, ad_account_id, start_date, end_date)
            await _sync_ad_daily_summary_to_db(db, ad_account_id, start_date, end_date)
            await db.commit()

            logger.info(
                f"[FAST SYNC] ✅ Complete for account {ad_account.fb_account_id}: "
                f"{len(campaign_rows)} campaigns, "
                f"{len(ad_sets_data) if ad_sets_data else 0} ad sets, "
                f"{len(ads_data) if ad_sets_data and ads_data else 0} ads"
            )

        except Exception as e:
            logger.error(f"[FAST SYNC] Failed for ad_account_id={ad_account_id}: {e}", exc_info=True)
            await db.rollback()


async def run_fast_sync_all_user_accounts(user_id: int):
    """
    Syncs campaigns for ALL ad accounts of a user in a SINGLE Meta Batch API call.
    Uses Meta's Batch API — 1 HTTP request regardless of how many accounts the user has.
    
    Flow: 1 HTTP request → campaigns for all accounts → saved to DB in parallel.
    
    Called by: meta_callback (OAuth) for maximum speed.
    """
    logger.info(f"[FAST SYNC ALL] Starting batch sync for user_id={user_id}")
    async with AsyncSessionLocal() as db:
        try:
            from sqlalchemy import select
            result = await db.execute(
                select(MetaAdAccount).filter(MetaAdAccount.user_id == user_id)
            )
            accounts = result.scalars().all()

            if not accounts:
                logger.warning(f"[FAST SYNC ALL] No ad accounts found for user_id={user_id}")
                return

            # Build input for batch API — all accounts share the same Meta token
            accounts_input = [
                {"fb_account_id": acc.fb_account_id, "access_token": acc.access_token}
                for acc in accounts
                if acc.access_token
            ]

            if not accounts_input:
                return

            # 1 HTTP request → campaigns for all accounts at once
            campaigns_by_account = await meta_service.batch_fetch_campaigns_for_accounts(accounts_input)

            # Build a quick lookup: fb_account_id → internal DB id
            account_id_map = {acc.fb_account_id: acc.id for acc in accounts}

            # Save all results to DB in parallel using asyncio.gather
            save_tasks = []
            for fb_account_id, campaigns_data in campaigns_by_account.items():
                internal_id = account_id_map.get(fb_account_id)
                if internal_id and campaigns_data:
                    save_tasks.append(
                        _save_campaigns_to_db(db, internal_id, campaigns_data)
                    )

            if save_tasks:
                await asyncio.gather(*save_tasks, return_exceptions=True)
                await db.commit()

            total_campaigns = sum(len(v) for v in campaigns_by_account.values())
            logger.info(
                f"[FAST SYNC ALL] Done for user_id={user_id}: "
                f"{len(accounts)} accounts, {total_campaigns} campaigns synced in 1 HTTP call."
            )

        except Exception as e:
            logger.error(f"[FAST SYNC ALL] Failed for user_id={user_id}: {e}", exc_info=True)
            await db.rollback()


async def _save_campaigns_to_db(db: AsyncSession, ad_account_id: int, campaigns_data: list):
    """Helper: upserts a list of campaign dicts to DB for one account (concurrent-safe)."""
    from sqlalchemy.dialects.postgresql import insert as pg_insert

    rows = [
        {
            "fb_campaign_id": camp.get("id"),
            "ad_account_id": ad_account_id,
            "name": camp.get("name"),
            "status": camp.get("status"),
            "objective": camp.get("objective", "UNKNOWN"),
        }
        for camp in campaigns_data
        if all([camp.get("id"), camp.get("name"), camp.get("status")])
    ]

    if not rows:
        return

    stmt = pg_insert(MetaCampaign).values(rows)
    stmt = stmt.on_conflict_do_update(
        index_elements=["fb_campaign_id"],
        set_={
            "name": stmt.excluded.name,
            "status": stmt.excluded.status,
            "objective": stmt.excluded.objective,
            "ad_account_id": stmt.excluded.ad_account_id,
        }
    )
    await db.execute(stmt)





async def _sync_daily_summary_to_db(db: AsyncSession, ad_account_id: int):
    """
    Fetches campaign and daily summary data and upserts it.
    """
    ad_account = await db.get(MetaAdAccount, ad_account_id)
    if not ad_account:
        raise FileNotFoundError(f"Ad Account with internal ID {ad_account_id} not found.")
    if not ad_account.access_token:
        raise ValueError(f"Access token for ad account {ad_account.fb_account_id} missing.")

    live_campaigns = await _fetch_live_from_meta_api(ad_account.fb_account_id, ad_account.access_token)
    if not live_campaigns:
        logger.info(f"Live API returned 0 campaigns for {ad_account.fb_account_id}.")
        return

    from sqlalchemy import select
    result = await db.execute(
        select(MetaCampaign).filter(MetaCampaign.ad_account_id == ad_account_id)
    )
    existing_campaigns_map = {c.fb_campaign_id: c for c in result.scalars()}

    insights_to_upsert = []

    for camp_data in live_campaigns:
        fb_id = camp_data['id'] 
        campaign = existing_campaigns_map.get(fb_id)

        name = camp_data.get('name')
        status = camp_data.get('status')
        objective = camp_data.get('objective')

        if not all([name, status, objective]):
            logger.error(f"Incomplete data from Meta for campaign {fb_id}. Skipping.")
            continue

        if not campaign:
            campaign = MetaCampaign(fb_campaign_id=fb_id, ad_account_id=ad_account.id, name=name, status=status, objective=objective)
            db.add(campaign)
            await db.flush() 
        else:
            campaign.name, campaign.status, campaign.objective = name, status, objective
            db.add(campaign)

        # --- SYNC CBO/ABO BUDGET STRATEGY ---
        # Meta API returns "campaign_budget_optimization": true/false
        is_cbo = camp_data.get("campaign_budget_optimization", False)

        campaign.campaign_budget_optimization = is_cbo   # ✅ ADD THIS
        campaign.budget_optimization_type = "CBO" if is_cbo else "ABO"

        # --- STITCH DAILY INSIGHTS ---
        try:
            insights_list = await meta_service.get_campaign_daily_insights(
                campaign_id=fb_id,
                access_token=ad_account.access_token
            )
        except Exception as e:
            logger.error(f"Failed to fetch daily insights for campaign {fb_id}: {e}")
            insights_list = []
        # --- END STITCH ---

        for daily_insight in insights_list:
            if daily_insight.get('error'): continue
            insight_date_str = daily_insight.get('date_start')
            if not insight_date_str: continue
            
            insight_date = datetime.strptime(insight_date_str, '%Y-%m-%d').date()
            actions_list = daily_insight.get('actions', [])
            
            conversions_count = _parse_conversion_from_actions(actions_list)
            revenue_val = _parse_revenue_from_actions(actions_list)
            spend_val = float(daily_insight.get('spend', 0))
            roas_val = (revenue_val / spend_val) if spend_val > 0 else 0.0
            
            cpa_val = 0.0
            cpa_list = daily_insight.get('cost_per_action_type', [])
            if cpa_list and isinstance(cpa_list, list) and len(cpa_list) > 0:
                try:
                    cpa_val = float(cpa_list[0].get('value', 0))
                except (ValueError, TypeError):
                    cpa_val = 0.0

            insight_data = {
                "campaign_id": campaign.id,
                "date": insight_date,
                "spend": spend_val,
                "impressions": int(float(daily_insight.get('impressions', 0))),
                "clicks": int(float(daily_insight.get('clicks', 0))),
                "reach": int(float(daily_insight.get('reach', 0))),
                "conversions": conversions_count,
                "revenue": revenue_val,
                "ctr": float(daily_insight.get('ctr', 0)),
                "cpc": float(daily_insight.get('cpc', 0)),
                "cpm": float(daily_insight.get('cpm', 0)),
                "cpa": cpa_val,
                "roas": roas_val,
                "frequency": float(daily_insight.get('frequency', 0))
            }
            insights_to_upsert.append(insight_data)

    if insights_to_upsert:
        logger.info(f"Bulk upserting {len(insights_to_upsert)} daily summary records...")
        insert_stmt = insert(CampaignDailySummary).values(insights_to_upsert)
        update_stmt = insert_stmt.on_conflict_do_update(
            index_elements=['campaign_id', 'date'], 
            set_={
                'spend': insert_stmt.excluded.spend,
                'impressions': insert_stmt.excluded.impressions,
                'clicks': insert_stmt.excluded.clicks,
                'reach': insert_stmt.excluded.reach,
                'conversions': insert_stmt.excluded.conversions,
                'revenue': insert_stmt.excluded.revenue,
                'ctr': insert_stmt.excluded.ctr,
                'cpc': insert_stmt.excluded.cpc,
                'cpm': insert_stmt.excluded.cpm,
                'cpa': insert_stmt.excluded.cpa,
                'roas': insert_stmt.excluded.roas,
                'frequency': insert_stmt.excluded.frequency,
            }
        )
        await db.execute(update_stmt)
    
    logger.info(f"Successfully synced {len(live_campaigns)} campaigns and their daily summaries.")

async def _sync_adset_daily_summary_to_db(db: AsyncSession, ad_account_id: int, start_date: str = None, end_date: str = None):
    """
    Fetches DAY-WISE insights for each Ad Set and upserts them.
    """
    logger.info(f"Sync Step: Syncing AD SET daily summaries for account {ad_account_id}")

    ad_account = await db.get(MetaAdAccount, ad_account_id)
    if not ad_account or not ad_account.access_token:
        logger.error("Ad account missing or token missing")
        return

    from sqlalchemy import select
    result = await db.execute(
        select(MetaAdSet)
        .join(MetaCampaign)
        .filter(MetaCampaign.ad_account_id == ad_account_id)
    )
    ad_sets = result.scalars().all()

    if not ad_sets:
        logger.info("No ad sets found, skipping ad set daily sync")
        return

    # 1. Collect all ad set IDs and map them to internal DB IDs
    ad_set_map = {a.fb_ad_set_id: a.id for a in ad_sets}
    fb_ad_set_ids = list(ad_set_map.keys())

    # 2. Fetch ALL insights in ONE batch call
    try:
        clean_account_id = ad_account.fb_account_id.replace("act_", "")
        insights_map = await meta_service.get_adset_daily_insights(
            ad_account_id=clean_account_id,
            access_token=ad_account.access_token,
            ad_set_ids=fb_ad_set_ids,
            start_date=start_date,
            end_date=end_date
        )
    except Exception as e:
        logger.error(f"[DB] ❌ Failed to fetch batch adset insights for account {ad_account_id}: {e}")
        return

    records = []

    # 3. Process the results from the map
    for fb_adset_id, insights in insights_map.items():
        internal_ad_set_id = ad_set_map.get(fb_adset_id)
        if not internal_ad_set_id:
            continue

        for i in insights:
            if not i.get("date_start"):
                continue

            actions = i.get("actions", [])
            conversions = _parse_conversion_from_actions(actions)
            revenue = _parse_revenue_from_actions(actions)
            spend = float(i.get("spend", 0))
            roas = (revenue / spend) if spend > 0 else 0.0

            records.append({
                "ad_set_id": internal_ad_set_id,
                "date": datetime.strptime(i["date_start"], "%Y-%m-%d").date(),
                "spend": spend,
                "impressions": int(float(i.get("impressions", 0))),
                "clicks": int(float(i.get("clicks", 0))),
                "reach": int(float(i.get("reach", 0))),
                "conversions": conversions,
                "revenue": revenue,
                "ctr": float(i.get("ctr", 0)),
                "cpc": float(i.get("cpc", 0)),
                "cpm": float(i.get("cpm", 0)),
                "frequency": float(i.get("frequency", 0)),
                "roas": roas,
            })

    if not records:
        logger.info("[DB] No ad set daily records to upsert")
        return

    logger.info(f"[DB] Bulk upserting {len(records)} ad set daily summary records...")
    stmt = insert(AdSetDailySummary).values(records)
    stmt = stmt.on_conflict_do_update(
        index_elements=["ad_set_id", "date"],
        set_={c: stmt.excluded[c] for c in stmt.excluded.keys() if c not in ("ad_set_id", "date")}
    )

    await db.execute(stmt)
    logger.info(f"[DB] ✅ Successfully upserted {len(records)} ad set daily summaries for account {ad_account_id}.")

async def _sync_ad_daily_summary_to_db(db: AsyncSession, ad_account_id: int, start_date: str = None, end_date: str = None):
    """
    Fetches DAY-WISE insights for each Ad and upserts them.
    """
    logger.info(f"Sync Step: Syncing AD daily summaries for account {ad_account_id}")

    ad_account = await db.get(MetaAdAccount, ad_account_id)
    if not ad_account or not ad_account.access_token:
        logger.error("Ad account missing or token missing")
        return

    from sqlalchemy import select
    result = await db.execute(
        select(MetaAd)
        .join(MetaAdSet)
        .join(MetaCampaign)
        .filter(MetaCampaign.ad_account_id == ad_account_id)
    )
    ads = result.scalars().all()

    if not ads:
        logger.info("No ads found, skipping ad daily sync")
        return

    # 1. Collect all ad IDs and map them to internal DB IDs
    ad_map = {a.fb_ad_id: a.id for a in ads}
    fb_ad_ids = list(ad_map.keys())

    # 2. Fetch ALL insights in ONE batch call
    try:
        clean_account_id = ad_account.fb_account_id.replace("act_", "")
        insights_map = await meta_service.get_ad_daily_insights(
            ad_account_id=clean_account_id,
            access_token=ad_account.access_token,
            ad_ids=fb_ad_ids,
            start_date=start_date,
            end_date=end_date
        )
    except Exception as e:
        logger.error(f"[DB] ❌ Failed to fetch batch ad insights for account {ad_account_id}: {e}")
        return

    records = []

    # 3. Process the results from the map
    for fb_ad_id, insights in insights_map.items():
        internal_ad_id = ad_map.get(fb_ad_id)
        if not internal_ad_id:
            continue

        for i in insights:
            if not i.get("date_start"):
                continue

            actions = i.get("actions", [])
            conversions = _parse_conversion_from_actions(actions)
            revenue = _parse_revenue_from_actions(actions)
            spend = float(i.get("spend", 0))
            roas = (revenue / spend) if spend > 0 else 0.0

            records.append({
                "ad_id": internal_ad_id,
                "date": datetime.strptime(i["date_start"], "%Y-%m-%d").date(),
                "spend": spend,
                "impressions": int(float(i.get("impressions", 0))),
                "clicks": int(float(i.get("clicks", 0))),
                "reach": int(float(i.get("reach", 0))),
                "conversions": conversions,
                "revenue": revenue,
                "ctr": float(i.get("ctr", 0)),
                "cpc": float(i.get("cpc", 0)),
                "cpm": float(i.get("cpm", 0)),
                "roas": roas,
            })

    if not records:
        logger.info("[DB] No ad daily records to upsert")
        return

    logger.info(f"[DB] Bulk upserting {len(records)} ad daily summary records...")
    
    from models.meta.ads import AdDailySummary
    
    stmt = insert(AdDailySummary).values(records)
    stmt = stmt.on_conflict_do_update(
        index_elements=["ad_id", "date"],
        set_={c: stmt.excluded[c] for c in stmt.excluded.keys() if c not in ("ad_id", "date")}
    )

    await db.execute(stmt)
    logger.info(f"[DB] ✅ Successfully upserted {len(records)} ad daily summaries for account {ad_account_id}.")


async def _sync_breakdown_insights_to_db(db: AsyncSession, ad_account_id: int):
    """
    Fetches granular breakdown data for all campaigns and upserts it.
    """
    logger.info(f"[DB] Starting demographic breakdown sync for ad account: {ad_account_id}")
    ad_account = await db.get(MetaAdAccount, ad_account_id)
    if not ad_account or not ad_account.access_token:
        logger.error(f"[DB] ❌ Cannot sync breakdowns, ad account {ad_account_id} not found or token missing.")
        return

    from sqlalchemy import select
    result = await db.execute(
        select(MetaCampaign).filter(MetaCampaign.ad_account_id == ad_account_id)
    )
    campaigns = result.scalars().all()
    
    if not campaigns:
        logger.info(f"No campaigns found in DB for ad account {ad_account_id}, skipping breakdown sync.")
        return

    breakdown_groups_to_sync = [
        ['age', 'gender'], # For Audience Performance
        ['region'],          # For Location Performance
        ['publisher_platform', 'platform_position'], # For Placement
        ['device_platform']  # For Device
    ]
    
    insights_to_upsert = []

    for campaign in campaigns:
        for breakdown_group in breakdown_groups_to_sync:
            logger.info(f"[DB] Fetching breakdown {breakdown_group} for campaign {campaign.fb_campaign_id} from Meta...")
            try:
                breakdown_data = await meta_service.get_campaign_breakdown_insights(
                    campaign.fb_campaign_id, 
                    ad_account.access_token,
                    breakdown_group
                )
                
                for daily_breakdown in breakdown_data: # <--- Loop variable is 'daily_breakdown'
                    insight_date_str = daily_breakdown.get('date_start')
                    if not insight_date_str: continue

                    breakdown_type = ",".join(breakdown_group) 
                    breakdown_value = ",".join(
                        [daily_breakdown.get(b, 'unknown') for b in breakdown_group]
                    ) 

                    insight_date = datetime.strptime(insight_date_str, '%Y-%m-%d').date()
                    actions_list = daily_breakdown.get('actions', [])
                    conversions_count = _parse_conversion_from_actions(actions_list)
                    revenue_val = _parse_revenue_from_actions(actions_list)
                    spend_val = float(daily_breakdown.get('spend', 0))
                    roas_val = (revenue_val / spend_val) if spend_val > 0 else 0.0
                    
                    cpa_val = 0.0
                    cpa_list = daily_breakdown.get('cost_per_action_type', [])
                    if cpa_list and isinstance(cpa_list, list) and len(cpa_list) > 0:
                        try:
                            cpa_val = float(cpa_list[0].get('value', 0))
                        except (ValueError, TypeError):
                            cpa_val = 0.0

                    # === THIS IS THE FIX (BUG #1) ===
                    # Changed `daily_insight` to `daily_breakdown` in all .get() calls
                    insight_data = {
                        "campaign_id": campaign.id,
                        "date": insight_date,
                        "breakdown_type": breakdown_type,
                        "breakdown_value": breakdown_value,
                        "spend": spend_val,
                        "impressions": int(float(daily_breakdown.get('impressions', 0))),
                        "clicks": int(float(daily_breakdown.get('clicks', 0))),
                        "reach": int(float(daily_breakdown.get('reach', 0))),
                        "conversions": conversions_count,
                        "revenue": revenue_val,
                        "ctr": float(daily_breakdown.get('ctr', 0)),
                        "cpc": float(daily_breakdown.get('cpc', 0)),
                        "cpm": float(daily_breakdown.get('cpm', 0)),
                        "cpa": cpa_val,
                        "roas": roas_val,
                        "frequency": float(daily_breakdown.get('frequency', 0))
                    }
                    # === END OF FIX ===
                    insights_to_upsert.append(insight_data)

            except Exception as e:
                logger.error(
                    f"Failed to sync breakdowns for campaign {campaign.fb_campaign_id} "
                    f"with group {breakdown_group}: {e}"
                )
                
    if insights_to_upsert:
        logger.info(f"[DB] Bulk upserting {len(insights_to_upsert)} daily breakdown records into CampaignBreakdownInsights table...")
        
        insert_stmt = insert(CampaignBreakdownInsights).values(insights_to_upsert)
        
        update_stmt = insert_stmt.on_conflict_do_update(
            index_elements=['campaign_id', 'date', 'breakdown_type', 'breakdown_value'],
            set_={
                'spend': insert_stmt.excluded.spend,
                'impressions': insert_stmt.excluded.impressions,
                'clicks': insert_stmt.excluded.clicks,
                'reach': insert_stmt.excluded.reach,
                'conversions': insert_stmt.excluded.conversions,
                'revenue': insert_stmt.excluded.revenue,
                'ctr': insert_stmt.excluded.ctr,
                'cpc': insert_stmt.excluded.cpc,
                'cpm': insert_stmt.excluded.cpm,
                'cpa': insert_stmt.excluded.cpa,
                'roas': insert_stmt.excluded.roas,
                'frequency': insert_stmt.excluded.frequency,
            }
        )
        await db.execute(update_stmt)
        logger.info(f"[DB] ✅ Successfully upserted {len(insights_to_upsert)} demographic breakdown records.")
    else:
        logger.info("[DB] No demographic breakdown records found to upsert.")
        
    logger.info(f"[DB] Finished breakdown insights sync for ad account {ad_account_id}.")



async def _sync_ad_sets_to_db(db: AsyncSession, ad_account_id: int):
    """
    Fetches ad set data for all campaigns in an account and upserts it.
    """
    ad_account = await db.get(MetaAdAccount, ad_account_id)
    if not ad_account or not ad_account.access_token:
        logger.error(f"Cannot sync ad sets, ad account {ad_account_id} not found or token missing.")
        return

    from sqlalchemy import select
    result = await db.execute(
        select(MetaCampaign).filter(MetaCampaign.ad_account_id == ad_account_id)
    )
    campaigns = result.scalars().all()
    
    if not campaigns:
        logger.info(f"No campaigns found in DB for ad account {ad_account_id}, skipping ad set sync.")
        return

    campaign_map = {c.fb_campaign_id: c.id for c in campaigns}
    fb_campaign_ids = list(campaign_map.keys())

    try:
        clean_ad_account_id = ad_account.fb_account_id.replace("act_", "")
        
        live_ad_sets = await meta_service.get_ad_sets_for_campaigns(
            ad_account_id=clean_ad_account_id,
            access_token=ad_account.access_token,
            campaign_ids=fb_campaign_ids
        )
    except Exception as e:
        logger.error(f"Failed to fetch live ad sets from Meta API for account {ad_account.fb_account_id}: {e}", exc_info=True)
        return

    ad_sets_to_upsert = []
    for ad_set_data in live_ad_sets:
        fb_campaign_id = ad_set_data.get("campaign_id")
        internal_campaign_id = campaign_map.get(fb_campaign_id)
        
        if not internal_campaign_id:
            logger.warning(f"Skipping ad set {ad_set_data.get('id')} - cannot find parent campaign {fb_campaign_id} in DB.")
            continue

        budget_type = "DAILY"
        budget_value_str = ad_set_data.get("daily_budget")
        if not budget_value_str or float(budget_value_str) == 0:
            budget_type = "LIFETIME"
            budget_value_str = ad_set_data.get("lifetime_budget")

        budget_value = 0.0
        if budget_value_str:
            try:
                budget_value = float(budget_value_str) / 100.0
            except ValueError:
                logger.warning(f"Could not parse budget value: {budget_value_str}")

        start_time_str = ad_set_data.get("start_time")
        end_time_str = ad_set_data.get("end_time")
        
        start_time_obj = date_parser.isoparse(start_time_str) if start_time_str else None
        end_time_obj = date_parser.isoparse(end_time_str) if end_time_str else None
        raw_cap = ad_set_data.get("spend_cap")
        ad_set_record = {
            "fb_ad_set_id": ad_set_data.get("id"),
            "campaign_id": internal_campaign_id,
            "name": ad_set_data.get("name"),
            "status": ad_set_data.get("status"),
            "budget_type": budget_type,
            "budget_value": budget_value,
            "start_time": start_time_obj,
            "end_time": end_time_obj,
            "targeting": ad_set_data.get("targeting", {}),
            # CBO spend cap: optional per-ad-set limit (cents → currency)
            "spend_cap": float(raw_cap) / 100.0 if raw_cap is not None else None,
        }
        ad_sets_to_upsert.append(ad_set_record)

    if ad_sets_to_upsert:
        logger.info(f"Bulk upserting {len(ad_sets_to_upsert)} ad set records...")
        
        insert_stmt = insert(MetaAdSet).values(ad_sets_to_upsert)
        
        update_stmt = insert_stmt.on_conflict_do_update(
            index_elements=['fb_ad_set_id'],
            set_={
                'name': insert_stmt.excluded.name,
                'status': insert_stmt.excluded.status,
                'budget_type': insert_stmt.excluded.budget_type,
                'budget_value': insert_stmt.excluded.budget_value,
                'start_time': insert_stmt.excluded.start_time,
                'end_time': insert_stmt.excluded.end_time,
                'targeting': insert_stmt.excluded.targeting,
            }
        )
        await db.execute(update_stmt)
    
    logger.info(f"Successfully synced {len(ad_sets_to_upsert)} ad sets for ad account {ad_account_id}.")


async def _fetch_live_from_meta_api(account_fb_id: str, access_token: str) -> List[Dict[str, Any]]:
    """
    Performs the API call to fetch campaigns.
    NOTE: Daily summaries are fetched separately in _sync_daily_summary_to_db
    """
    clean_account_id = account_fb_id.replace("act_", "")
    
    # 1. 🟢 FIX: Allow specific dummy/graph IDs to pass validation
    is_dummy_account = "graph" in clean_account_id or "dummy" in clean_account_id
    
    # Validation: Must be a number OR one of our special dummy accounts
    if not clean_account_id or (not clean_account_id.isdigit() and not is_dummy_account):
        raise ValueError(f"Invalid or placeholder ad account ID format: '{account_fb_id}'")

    # 2. 🟢 BYPASS META API: If it's a dummy account, return empty list.
    # This prevents the app from calling Meta (which would fail) and tells the
    # sync logic: "No updates from API, keep the existing data in the Database."
    if is_dummy_account:
        logger.info(f"⚡ [BYPASS] Dummy Account {account_fb_id} detected. SKIPPING Meta Sync to use local DB data.")
        return [] 

    # --- Normal Logic for Real Accounts (Only runs if ID is a number) ---
    logger.info(f"Fetching live CAMPAIGN STRUCTURE from Meta API for: act_{clean_account_id}")

    try:
        # Call the correct service function
        enriched_campaigns_data = await meta_service.fetch_full_account_data(
            ad_account_id=clean_account_id,
            access_token=access_token
        )
        
        # Extract the list of campaigns from the response dictionary
        enriched_campaigns = enriched_campaigns_data.get("campaigns", [])
        
        logger.info(f"Successfully fetched {len(enriched_campaigns)} campaign structures from Meta.")
        return enriched_campaigns
        
    except MetaAPIError as e:
        logger.error(f"Meta API error fetching data for account act_{clean_account_id}: {e}")
        raise
    except Exception as e:
        logger.error(f"An unexpected error occurred while fetching live Meta data: {e}")
        raise

async def _get_campaigns_from_db(db: AsyncSession, ad_account_id: int) -> List[MetaCampaign]:
    """
    Retrieves all campaigns for an ad account from the local database,
    eagerly loading their DAILY SUMMARIES, AD SETS, and BREAKDOWNS.
    """
    logger.info(f"Querying local database for campaigns with ad_account_id: {ad_account_id}")
    try:
        from sqlalchemy import select
        
# In campaign_data.py -> _get_campaigns_from_db

        logger.info(f"[DB] Querying campaigns for ad account {ad_account_id} with joined relations (summaries, ad sets, breakdowns)...")
        query = (
            select(MetaCampaign)
            .options(
                # 1. Load Campaign Daily Summaries
                joinedload(MetaCampaign.daily_summaries),
                
                # 2. Load Ad Sets AND their nested Daily Summaries
                joinedload(MetaCampaign.ad_sets).joinedload(MetaAdSet.daily_summaries),
                
                # 3. Load Ad Sets -> Ads -> Ad Daily Summaries
                joinedload(MetaCampaign.ad_sets).joinedload(MetaAdSet.ads).joinedload(MetaAd.daily_summaries),
                
                # 4. Load Breakdown Insights
                joinedload(MetaCampaign.breakdown_insights)
            )
            .filter(MetaCampaign.ad_account_id == ad_account_id)
        )
        
        result = await db.execute(query)
        campaigns = result.scalars().unique().all()
        
        logger.info(f"Found {len(campaigns)} campaigns in the database (with ad sets, summaries, and breakdowns).")
        return campaigns
    except Exception as e:
        logger.error(f"Database query failed for account {ad_account_id}: {e}", exc_info=True)
        return []