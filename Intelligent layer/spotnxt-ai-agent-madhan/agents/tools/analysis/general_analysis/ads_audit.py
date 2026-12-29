import logging
from typing import Dict, Any
from collections import defaultdict
from datetime import datetime, timedelta

from langchain_core.runnables import RunnableConfig
from agents.state import AgentState
from agents.utils import get_task_logger
from services.meta.meta_api import MetaAdsService
from services.meta.campaign_data import upsert_audience_demographics, get_audience_demographics_from_db

from db.session import AsyncSessionLocal
from models.meta.ad_accounts import MetaAdAccount
from sqlalchemy import select, text

from utils.audit_logger import create_audit_logger

logger = logging.getLogger(__name__)
meta_service = MetaAdsService()

# =========================================================
# HELPERS
# =========================================================
def _extract_funnel_steps(insight: dict) -> Dict[str, int]:
    """Extracts common funnel steps from the 'actions' list."""
    steps = {"add_to_cart": 0, "purchase": 0, "lead": 0, "complete_registration": 0}
    for a in insight.get("actions", []):
        action_type = a.get("action_type")
        val = int(float(a.get("value", 0)))
        
        if action_type in ("add_to_cart", "offsite_conversion.fb_pixel_add_to_cart"):
            steps["add_to_cart"] += val
        elif action_type in ("purchase", "offsite_conversion.fb_pixel_purchase"):
            steps["purchase"] += val
        elif action_type in ("lead", "offsite_conversion.fb_pixel_lead"):
            steps["lead"] += val
        elif action_type in ("complete_registration", "offsite_conversion.fb_pixel_complete_registration"):
            steps["complete_registration"] += val
            
    return steps

def _extract_conversions(insight: dict) -> int:
    steps = _extract_funnel_steps(insight)
    # Return lead if it's a lead objective, otherwise purchase, or max of registration/others
    return steps["purchase"] or steps["lead"] or steps["complete_registration"] or 0

def _extract_purchase_value(insight: dict) -> float:
    for v in insight.get("action_values", []):
        if v.get("action_type") in (
            "purchase",
            "offsite_conversion.fb_pixel_purchase",
        ):
            try:
                return float(v.get("value") or 0)
            except Exception:
                return 0.0
    return 0.0


def _build_daily_summaries(insights: list) -> list:
    summaries = []
    for i in insights:
        conv = _extract_conversions(i)
        funnel = _extract_funnel_steps(i)
        purchase_value = _extract_purchase_value(i)
        summaries.append({
            "date": i.get("date_start"),
            "date_start": i.get("date_start"),
            "spend": float(i.get("spend") or 0),
            "impressions": int(i.get("impressions") or 0),
            "clicks": int(i.get("clicks") or 0),
            "reach": int(i.get("reach") or 0),
            "conversions": conv,
            "results": conv,
            "add_to_cart": funnel["add_to_cart"],
            "purchases": funnel["purchase"],
            "purchase_value": purchase_value,
            "ctr": float(i.get("ctr") or 0),
            "cpc": float(i.get("cpc") or 0),
            "cpm": float(i.get("cpm") or 0),
            "frequency": float(i.get("frequency") or 0),
        })
    return summaries


# NOTE: Mock data generator removed - system only uses real Meta API data now


# =========================================================
# DB CREDENTIAL FETCH
# =========================================================
async def _get_credentials(ad_account_id: str, user_id: int):
    async with AsyncSessionLocal() as db:
        fb_acc_id_str = str(ad_account_id)
        logger.info(f"[DB] Fetching credentials ad_account_id={fb_acc_id_str}, user_id={user_id}")

        acc = await db.scalar(
            select(MetaAdAccount).where(
                MetaAdAccount.fb_account_id == fb_acc_id_str,
                MetaAdAccount.user_id == user_id
            )
        )

        if not acc:
            raise ValueError("Ad Account not found in DB")

        logger.info(f"[DB] Credentials found fb_id={acc.fb_account_id}")

        return {
            "token": acc.access_token,
            "fb_id": acc.fb_account_id.replace("act_", "")
        }


# Helpers for type-agnostic data access (Dict vs SQLAlchemy Obj)
def get_id(obj):
    if isinstance(obj, dict): 
        # Prioritize FB (Meta) IDs over internal DB IDs for external lookups
        return str(obj.get("fb_campaign_id") or obj.get("fb_ad_set_id") or obj.get("fb_ad_id") or obj.get("id") or "")
    return str(getattr(obj, "fb_campaign_id", None) or getattr(obj, "fb_ad_set_id", None) or getattr(obj, "fb_ad_id", None) or getattr(obj, "id", ""))

def get_val(obj, key, default=None):
    if isinstance(obj, dict): return obj.get(key, default)
    return getattr(obj, key, default)

def set_val(obj, key, value):
    if isinstance(obj, dict): obj[key] = value
    else: setattr(obj, key, value)

# =========================================================
# MAIN AUDIT NODE
# =========================================================
async def ads_audit_node(
    state: AgentState,
    config: RunnableConfig
) -> Dict[str, Any]:
    """
    STEP 1:
    Build FULL hierarchy using the Platform Adapter:
    Campaign → Ad Set (Ad Group) → Ad
    with daily_summaries at EACH level
    """

    status_logger = get_task_logger(config)
    
    platform = state.get("platform", "meta")
    await status_logger.start_step(f"Fetching {platform.capitalize()} Ads Data")

    ad_account_id = str(state.get("ad_account_id", ""))
    user_id = state.get("user_id")
    mode = state.get("mode", "normal_audit")
    
    # Extract Campaign IDs from Config (if provided)
    config_obj = state.get("config", {})
    campaign_ids = config_obj.get("campaign_ids", [])
    
    # Use generic ads_data field for cached state
    cached_data_key = "ads_data" if "ads_data" in state and state["ads_data"] else "meta_ads_data"
    
    if isinstance(state.get(cached_data_key), list):
        for camp in state[cached_data_key]:
            c_id = str(camp.get("platform_id") or camp.get("fb_campaign_id") or camp.get("id", ""))
            if c_id and c_id not in campaign_ids:
                campaign_ids.append(c_id)

    audit_logger = create_audit_logger(ad_account_id, user_id, mode)
    audit_logger.start_audit()

    audit_logger.log_node_start(
        node_name="fetch_data",
        file_name="ads_audit.py",
        input_data={
            "platform": platform,
            "ad_account_id": ad_account_id,
            "user_id": user_id,
            "has_cached_data": cached_data_key in state
        }
    )

    # -------------------------------------------------
    # CACHE SHORT-CIRCUIT (SAFE)
    # -------------------------------------------------
    if isinstance(state.get(cached_data_key), list) and state[cached_data_key]:
        campaigns = state[cached_data_key]
        if "ad_sets" not in campaigns[0] or not campaigns[0].get("name") or not campaigns[0].get("ad_sets"):
            logger.warning(f"[CACHE] {cached_data_key} is incomplete (missing ad_sets or name) → rebuilding")
        else:
            audit_logger.log_decision("Data Source", "CACHED (FULL STRUCTURE)")
            await status_logger.complete_step(f"Using cached {platform} data")
            
            existing_token = state.get("access_token")
            if not existing_token:
                try:
                    creds = await _get_credentials(ad_account_id, user_id)
                    existing_token = creds["token"]
                except Exception as cred_e:
                    logger.warning(f"[CACHE] Could not fetch credentials: {cred_e}")

            c_ids = [get_id(c) for c in campaigns]
            s_ids = [get_id(s) for c in campaigns for s in c.get("ad_sets", [])]
            a_ids = [get_id(a) for c in campaigns for s in c.get("ad_sets", []) for a in s.get("ads", [])]
            
            return {
                "campaign_ids_all": c_ids,
                "adset_ids_all": s_ids,
                "ad_ids_all": a_ids,
                "access_token": existing_token,
                "ads_data": campaigns,
                "meta_ads_data": campaigns # Backward compatibility
            }

    try:
        # -------------------------------------------------
        # REAL FETCH VIA PLATFORM ADAPTER
        # -------------------------------------------------
        from services.platforms.factory import get_platform_adapter
        adapter = get_platform_adapter(platform)
        
        creds = await _get_credentials(ad_account_id, user_id)
        access_token = creds["token"]
        clean_account_id = creds["fb_id"] if platform == "meta" else ad_account_id
        
        # 1. Fetch Raw Entities from Adapter
        norm_campaigns = await adapter.fetch_campaigns(clean_account_id, access_token)
        if campaign_ids:
            norm_campaigns = [c for c in norm_campaigns if c.platform_id in campaign_ids]
            
        norm_ad_groups = await adapter.fetch_ad_groups(clean_account_id, access_token)
        norm_ads = await adapter.fetch_ads(clean_account_id, access_token)
        
        # Fetch 30 days of insights
        end_date = datetime.now()
        start_date = end_date - timedelta(days=30)
        date_range = {"since": start_date.strftime("%Y-%m-%d"), "until": end_date.strftime("%Y-%m-%d")}
        norm_insights = await adapter.fetch_insights(clean_account_id, access_token, date_range=date_range)
        
        logger.info(
            f"[FETCH] Platform={platform}, campaigns={len(norm_campaigns)}, "
            f"ad_groups={len(norm_ad_groups)}, ads={len(norm_ads)}, insights={len(norm_insights)}"
        )

        # -------------------------------------------------
        # STITCH HIERARCHY (Mapping Normalized models back to legacy dict tree)
        # -------------------------------------------------
        # The rules engine and insights generator expect the legacy tree:
        # campaign -> ad_sets -> ads (each with daily_summaries)
        
        adsets_by_campaign = defaultdict(list)
        for ag in norm_ad_groups:
            # Map NormalizedAdGroup to legacy dict format
            ag_dict = {
                "id": ag.platform_id,
                "fb_ad_set_id": ag.platform_id,
                "name": ag.name,
                "status": ag.status,
                "campaign_id": ag.campaign_platform_id,
                "daily_budget": ag.budget,
                "optimization_goal": ag.optimization_goal,
                "targeting": ag.targeting,
                "ads": [],
                "daily_summaries": []
            }
            # Merge any extra platform-specific fields
            ag_dict.update(ag.extra)
            adsets_by_campaign[str(ag.campaign_platform_id)].append(ag_dict)

        ads_by_adset = defaultdict(list)
        for a in norm_ads:
            # Map NormalizedAd to legacy dict format
            ad_dict = {
                "id": a.platform_id,
                "fb_ad_id": a.platform_id,
                "name": a.name,
                "status": a.status,
                "adset_id": a.ad_group_platform_id,
                "daily_summaries": []
            }
            # Add RSA components for Google
            if a.headlines: ad_dict["headlines"] = a.headlines
            if a.descriptions: ad_dict["descriptions"] = a.descriptions
            if a.image_url: ad_dict["image_url"] = a.image_url
            ad_dict.update(a.extra)
            ads_by_adset[str(a.ad_group_platform_id)].append(ad_dict)
            
        # Group insights by entity ID
        insights_by_campaign = defaultdict(list)
        insights_by_adset = defaultdict(list)
        insights_by_ad = defaultdict(list)
        
        for ins in norm_insights:
            # Map NormalizedInsight to legacy insight dict format
            ins_dict = {
                "date_start": ins.date,
                "spend": ins.spend,
                "impressions": ins.impressions,
                "clicks": ins.clicks,
                "reach": ins.reach,
                "actions": [{"action_type": "purchase", "value": ins.conversions}] if ins.conversions else [],
                "ctr": ins.ctr,
                "cpc": ins.cpc,
                "cpm": ins.cpm,
                "frequency": ins.frequency
            }
            # Google-specific fields
            if ins.quality_score is not None:
                ins_dict["quality_score"] = ins.quality_score
            if ins.impression_share is not None:
                ins_dict["impression_share"] = ins.impression_share
            
            if ins.ad_platform_id:
                insights_by_ad[str(ins.ad_platform_id)].append(ins_dict)
            elif ins.ad_group_platform_id:
                insights_by_adset[str(ins.ad_group_platform_id)].append(ins_dict)
            elif ins.campaign_platform_id:
                insights_by_campaign[str(ins.campaign_platform_id)].append(ins_dict)

        # -------------------------------------------------
        # BUILD FULL TREE
        # -------------------------------------------------
        campaigns_tree = []
        for c in norm_campaigns:
            c_id = str(c.platform_id)
            c_dict = {
                "id": c_id,
                "fb_campaign_id": c_id,
                "name": c.name,
                "status": c.status,
                "objective": c.objective,
                "daily_budget": c.budget,
                "ad_sets": adsets_by_campaign.get(c_id, []),
                "daily_summaries": []
            }
            c_dict.update(c.extra)
            
            total_spend = 0
            total_impressions = 0
            total_clicks = 0
            total_conversions = 0

            for s_dict in c_dict["ad_sets"]:
                s_id = str(s_dict["id"])
                
                # Build adset summaries
                adset_summaries = _build_daily_summaries(insights_by_adset.get(s_id, []))
                s_dict["daily_summaries"] = adset_summaries

                for d in adset_summaries:
                    total_spend += d["spend"]
                    total_impressions += d["impressions"]
                    total_clicks += d["clicks"]
                    total_conversions += d["conversions"]

                s_dict["ads"] = ads_by_adset.get(s_id, [])

                for a_dict in s_dict["ads"]:
                    a_id = str(a_dict["id"])
                    a_dict["daily_summaries"] = _build_daily_summaries(insights_by_ad.get(a_id, []))

            # Create campaign-level summary
            spend = total_spend
            imps = total_impressions
            clicks = total_clicks
            convs = total_conversions

            ctr = (clicks / imps * 100) if imps else 0
            cpc = (spend / clicks) if clicks else 0

            c_dict["daily_summaries"] = [{
                "date": "total",
                "date_start": "total",
                "spend": spend,
                "impressions": imps,
                "clicks": clicks,
                "reach": imps,
                "conversions": convs,
                "results": convs,
                "ctr": ctr,
                "cpc": cpc
            }]
            
            campaigns_tree.append(c_dict)

        # -------------------------------------------------
        # FILTER CAMPAIGNS (Keep ACTIVE)
        # -------------------------------------------------
        active_campaigns = [c for c in campaigns_tree if c.get("status") in ("ACTIVE", "ENABLED")]
        paused_campaigns = [c for c in campaigns_tree if c.get("status") not in ("ACTIVE", "ENABLED")]

        if not active_campaigns and paused_campaigns:
            logger.info(f"[AUDIT] No active campaigns found. Falling back to recent paused campaigns.")
            clean_data = paused_campaigns[:10]
            data_source_msg = f"Found 0 active, auditing {len(clean_data)} paused campaigns"
        else:
            clean_data = active_campaigns
            data_source_msg = f"Found {len(clean_data)} active campaigns"

        audit_logger.log_node_complete(
            node_name="fetch_data",
            output_data={
                "active_campaigns": len(active_campaigns),
                "paused_campaigns": len(paused_campaigns),
                "audited_count": len(clean_data),
                "source": "adapter"
            },
            success=True
        )

        await status_logger.complete_step(data_source_msg)
        
        # Get account details
        acct_details = await adapter.get_account_details(clean_account_id, access_token)
        currency = acct_details.get("currency", "USD")
        timezone = acct_details.get("timezone_name", "UTC")

        return {
            "ads_data": clean_data,
            "meta_ads_data": clean_data, # Backward compatibility for legacy downstream nodes
            "google_ads_data": clean_data if platform == "google" else [],
            "ad_account_currency": currency,
            "ad_account_timezone": timezone,
            "account_budget_info": acct_details,
            "campaign_ids_all": [get_id(c) for c in campaigns_tree],
            "adset_ids_all": [get_id(s) for c in campaigns_tree for s in c.get("ad_sets", [])],
            "ad_ids_all": [get_id(a) for c in campaigns_tree for s in c.get("ad_sets", []) for a in s.get("ads", [])],
            "access_token": access_token
        }

    except Exception as e:
        logger.exception("Audit fetch failed")
        audit_logger.log_error("fetch_data", str(e))
        await status_logger.add_detail(str(e), icon="❌")
        return {"error": str(e)}


# =========================================================
# NEW: DEDICATED DEMOGRAPHICS NODE
# =========================================================
async def fetch_demographics_node(
    state: AgentState,
    config: RunnableConfig
) -> Dict[str, Any]:
    """
    STEP 1.5:
    A dedicated step for demographics so they are BLOCKING and VISIBLE in UI.
    Uses IDs passed from fetch_data node to avoid duplicate hierarchy extraction.
    """
    status_logger = get_task_logger(config)
    await status_logger.start_step("Syncing Audience Demographics")

    ad_account_id = str(state.get("ad_account_id", ""))
    user_id = state.get("user_id")
    mode = state.get("mode", "normal_audit")

    audit_logger = create_audit_logger(ad_account_id, user_id, mode)

    platform = state.get("platform", "meta")
    
    if platform != "meta":
        logger.info(f"[DEMO] Skipping demographics fetch for platform: {platform}")
        await status_logger.complete_step(f"Demographics not applicable for {platform.capitalize()}")
        return {"audience_demographics": {"campaign": {}, "adset": {}, "ad": {}}, "audience_demographics_list": []}

    try:
        # ─────────────────────────────────────────────────────────────────
        # STRATEGY 1: Use demographics already pre-fetched by fetch_data
        # (set as audience_demographics_raw in state during the fresh fetch)
        # ─────────────────────────────────────────────────────────────────
        audience_demographics_raw = state.get("audience_demographics_raw")
        if audience_demographics_raw:
            logger.info(
                f"[DEMO] ✅ Using pre-fetched demographics from state: "
                f"campaigns={len(audience_demographics_raw.get('campaign', {}))}, "
                f"adsets={len(audience_demographics_raw.get('adset', {}))}, "
                f"ads={len(audience_demographics_raw.get('ad', {}))}"
            )
            demo_data_api = audience_demographics_raw
        else:
            # ─────────────────────────────────────────────────────────────
            # STRATEGY 2: Fetch fresh from Meta API using own credentials
            # ─────────────────────────────────────────────────────────────
            logger.info("[DEMO] No pre-fetched demographics — fetching credentials & calling Meta API")
            try:
                creds = await _get_credentials(ad_account_id, user_id)
                access_token = creds["token"]
                clean_fb_id  = creds["fb_id"]
            except Exception as cred_e:
                logger.warning(f"[DEMO] Could not fetch credentials: {cred_e} — skipping demographics")
                await status_logger.complete_step("Demographics not available (credential error)")
                return {"audience_demographics": {"campaign": {}, "adset": {}, "ad": {}}, "audience_demographics_list": []}

            # Extract entity IDs directly from the campaigns already in state
            cached_data_key = "ads_data" if "ads_data" in state and state["ads_data"] else "meta_ads_data"
            campaigns_in_state = state.get(cached_data_key, [])
            campaign_ids_all = [get_id(c) for c in campaigns_in_state]
            adset_ids_all    = [get_id(s) for c in campaigns_in_state for s in c.get("ad_sets", [])]
            ad_ids_all       = [get_id(a) for c in campaigns_in_state for s in c.get("ad_sets", []) for a in s.get("ads", [])]

            logger.info(
                f"[DEMO] Extracted from state: campaigns={len(campaign_ids_all)}, "
                f"adsets={len(adset_ids_all)}, ads={len(ad_ids_all)}"
            )

            audit_logger.log_node_start(
                node_name="fetch_demographics",
                file_name="ads_audit.py",
                input_data={"entities": len(campaign_ids_all) + len(adset_ids_all) + len(ad_ids_all)}
            )

            try:
                demo_data_api = await meta_service.fetch_audience_demographics(
                    clean_fb_id, access_token,
                    campaign_ids_all, adset_ids_all, ad_ids_all
                )
                if demo_data_api:
                    async with AsyncSessionLocal() as db:
                        await upsert_audience_demographics(db, demo_data_api)
            except Exception as api_e:
                logger.error(f"[DEMO] API fetch failed: {api_e}")
                demo_data_api = None

        # ─────────────────────────────────────────────────────────────────────
        # Build final audience_demographics from the API response
        # ─────────────────────────────────────────────────────────────────────
        if demo_data_api:
            audience_demographics = demo_data_api

            logger.info(
                f"[DEMO] Using fresh API data: "
                f"campaigns={len(demo_data_api.get('campaign', {}))}, "
                f"adsets={len(demo_data_api.get('adset', {}))}, "
                f"ads={len(demo_data_api.get('ad', {}))}"
            )
        else:
            logger.warning("[DEMO] API returned no data — demographics will be empty")
            audience_demographics = {"campaign": {}, "adset": {}, "ad": {}}


        # 3. Flaten for SignalAggregator
        audience_demographics_list = []
        for level in ["campaign", "adset", "ad"]:
            for entity_id, breakdowns in audience_demographics.get(level, {}).items():
                for breakdown_type, records in breakdowns.items():
                    if isinstance(records, list):
                        for r in records:
                            normalized = dict(r)
                            normalized["breakdown_type"] = breakdown_type
                            normalized["breakdown_value"] = r.get(breakdown_type)
                            audience_demographics_list.append(normalized)

        # 4. Attach to ads_data (Update the tree in state)
        # Note: state tree is Mutable, so we can update it in-place
        campaigns = state.get(cached_data_key, [])
        demo_campaign = audience_demographics.get("campaign", {})
        demo_adset    = audience_demographics.get("adset", {})
        demo_ad       = audience_demographics.get("ad", {})

        for c in campaigns:
            c_id = get_id(c)
            c["audience_demographics"] = demo_campaign.get(c_id, {})
            for s in c.get("ad_sets", []):
                s_id = get_id(s)
                s["audience_demographics"] = demo_adset.get(s_id, {})
                for a in s.get("ads", []):
                    a_id = get_id(a)
                    a["audience_demographics"] = demo_ad.get(a_id, {})

        audit_logger.log_node_complete(
            node_name="fetch_demographics",
            output_data={"records": len(audience_demographics_list)},
            success=True
        )

        if not audience_demographics_list:
            await status_logger.complete_step("Demographics details not loaded into dashboard (Insufficient data)")
        else:
            await status_logger.complete_step(f"Successfully processed {len(audience_demographics_list)} demographic records")

        return {
            "ads_data": campaigns,
            "meta_ads_data": campaigns, # Updated tree
            "audience_demographics": audience_demographics,
            "audience_demographics_list": audience_demographics_list
        }

    except Exception as e:
        logger.exception("[DEMO] Node crashed")
        await status_logger.add_detail(f"Error fetching demographics: {str(e)}", icon="⚠️")
        await status_logger.complete_step("Demographics skipped due to internal error")
        return {
            "audience_demographics": {"campaign": {}, "adset": {}, "ad": {}},
            "audience_demographics_list": []
        }