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

from services.plan_service import _get_india_capabilities, _get_international_capabilities
from models.subscription import PlanTier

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
async def meta_ads_audit_node(
    state: AgentState,
    config: RunnableConfig
) -> Dict[str, Any]:
    """
    STEP 1:
    Build FULL hierarchy:
    Campaign → Ad Set → Ad
    with daily_summaries at EACH level
    """

    status_logger = get_task_logger(config)
    await status_logger.start_step("Fetching Meta Ads Data")

    ad_account_id = str(state.get("ad_account_id", ""))
    user_id = state.get("user_id")
    mode = state.get("mode", "normal_audit")
    
    # Extract Campaign IDs from Config (if provided)
    config_obj = state.get("config", {})
    campaign_ids = config_obj.get("campaign_ids", [])
    
    # Merge with any IDs from the frontend snapshot (meta_ads_data)
    if isinstance(state.get("meta_ads_data"), list):
        for camp in state["meta_ads_data"]:
            c_id = str(camp.get("fb_campaign_id") or camp.get("id", ""))
            if c_id and c_id not in campaign_ids:
                campaign_ids.append(c_id)

    if campaign_ids:
        logger.info(f"[AUDIT] Target Campaigns detected (merged): {campaign_ids}")
        # --- AUTO-CORRECT MISMATCHED AD ACCOUNT ---
        try:
            async with AsyncSessionLocal() as db_session:
                res = await db_session.execute(text(f"SELECT ad_account_id FROM meta_campaigns WHERE fb_campaign_id = '{campaign_ids[0]}'"))
                row = res.fetchone()
                if row:
                    act_id = row[0]
                    acc = await db_session.scalar(select(MetaAdAccount).where(MetaAdAccount.id == act_id))
                    if acc and acc.fb_account_id and acc.fb_account_id.replace("act_", "") != str(ad_account_id).replace("act_", ""):
                        logger.warning(f"[AUDIT] Fixing mismatched ad_account_id: {ad_account_id} -> {acc.fb_account_id}")
                        ad_account_id = acc.fb_account_id
                        state["ad_account_id"] = ad_account_id
        except Exception as fix_e:
            logger.warning(f"[AUDIT] Failed to auto-correct ad_account_id: {fix_e}")

    user_tier_str = state.get("user_tier", "STARTER")
    user_currency = state.get("ad_account_currency", "INR")  # Fallback to ad account currency if user currency not set
    if "user_currency" in state and state["user_currency"]:
        user_currency = state["user_currency"]
        
    try:
        tier_enum = PlanTier(user_tier_str)
    except Exception:
        tier_enum = PlanTier.STARTER
        
    if user_currency == "USD":
        caps = _get_international_capabilities(tier_enum)
    else:
        caps = _get_india_capabilities(tier_enum)
        
    model_name = caps.get("model_text_primary", "unknown_model")
    mode = state.get("mode") or caps.get("audit_depth", "normal_audit")
    audit_logger = create_audit_logger(ad_account_id, user_id, mode, model_name)
    audit_logger.start_audit()

    audit_logger.log_node_start(
        node_name="fetch_data",
        file_name="meta_ads_audit.py",
        input_data={
            "ad_account_id": ad_account_id,
            "user_id": user_id,
            "has_cached_data": "meta_ads_data" in state
        }
    )

    # -------------------------------------------------
    # CACHE SHORT-CIRCUIT (SAFE)
    # -------------------------------------------------
    if isinstance(state.get("meta_ads_data"), list) and state["meta_ads_data"]:
        campaigns = state["meta_ads_data"]
        # CRITICAL FIX: Also rebuild if 'name' is missing or 'ad_sets' is empty list.
        if "ad_sets" not in campaigns[0] or not campaigns[0].get("name") or not campaigns[0].get("ad_sets"):
            logger.warning("[CACHE] meta_ads_data is incomplete (missing ad_sets or name) → rebuilding")
        else:
            audit_logger.log_decision("Data Source", "CACHED (FULL STRUCTURE)")
            await status_logger.complete_step("Using cached meta_ads_data")
            # ✅ CRITICAL FIX: Even on cache hit, we must emit IDs + token for
            # fetch_demographics_node which runs next in the graph.
            # Re-use access_token already in state if available (avoids credential DB noise).
            existing_token = state.get("access_token")
            if not existing_token:
                try:
                    creds = await _get_credentials(ad_account_id, user_id)
                    existing_token = creds["token"]
                except Exception as cred_e:
                    logger.warning(f"[CACHE] Could not fetch credentials for demographics: {cred_e}")

            c_ids = [get_id(c) for c in campaigns]
            s_ids = [get_id(s) for c in campaigns for s in c.get("ad_sets", [])]
            a_ids = [get_id(a) for c in campaigns for s in c.get("ad_sets", []) for a in s.get("ads", [])]
            logger.info(
                f"[CACHE] Emitting IDs for demographics: campaigns={len(c_ids)}, "
                f"adsets={len(s_ids)}, ads={len(a_ids)}, token={'✅' if existing_token else '❌'}"
            )
            return {
                "campaign_ids_all": c_ids,
                "adset_ids_all": s_ids,
                "ad_ids_all": a_ids,
                "access_token": existing_token,
            }

    try:
        # -------------------------------------------------
        # REAL FETCH FROM META API (No Mock Data)
        # -------------------------------------------------
        creds = await _get_credentials(ad_account_id, user_id)
        data = await meta_service.fetch_full_account_data(
            creds["fb_id"],
            creds["token"],
            campaign_ids=campaign_ids
        )

        # Unpack Data (Works for both Real and Mock)
        campaigns = data.get("campaigns", [])
        ad_sets = data.get("ad_sets", [])
        ads = data.get("ads", [])


        # --- Demographics Step: Split into a separate node for visibility ---
        # (The following code was moved to fetch_demographics_node)

        # NOTE: insights_results keys match entity IDs for easy stitching downstream
        campaign_insights = data.get("insights", {})
        adset_insights = data.get("adset_insights", {})
        ad_insights = data.get("ad_insights", {})

        logger.info(
            f"[FETCH] campaigns={len(campaigns)}, "
            f"ad_sets={len(ad_sets)}, ads={len(ads)}"
        )

        # -------------------------------------------------
        # STITCH HIERARCHY (CRITICAL)
        # -------------------------------------------------
        adsets_by_campaign = defaultdict(list)
        for s in ad_sets:
            c_id_of_s = get_val(s, "campaign_id")
            if c_id_of_s:
                adsets_by_campaign[str(c_id_of_s)].append(s)

        ads_by_adset = defaultdict(list)
        for a in ads:
            s_id_of_a = get_val(a, "adset_id")
            if s_id_of_a:
                ads_by_adset[str(s_id_of_a)].append(a)

        # -------------------------------------------------
        # BUILD FULL TREE
        # -------------------------------------------------
        for c in campaigns:
            c_id = get_id(c)

            set_val(c, "ad_sets", adsets_by_campaign.get(c_id, []))
            set_val(c, "daily_budget", float(get_val(c, "daily_budget", 0) or 0))
            set_val(c, "campaign_budget_optimization", get_val(c, "campaign_budget_optimization", False))
            
            total_spend = 0
            total_impressions = 0
            total_clicks = 0
            total_conversions = 0

            for s in get_val(c, "ad_sets", []):
                s_id = get_id(s)

                adset_summaries = _build_daily_summaries(adset_insights.get(s_id, []))
                set_val(s, "daily_summaries", adset_summaries)

                for d in adset_summaries:
                    total_spend += d["spend"]
                    total_impressions += d["impressions"]
                    total_clicks += d["clicks"]
                    total_conversions += d["conversions"]

                set_val(s, "ads", ads_by_adset.get(s_id, []))

                for a in get_val(s, "ads", []):
                    a_id = get_id(a)
                    set_val(a, "daily_summaries", _build_daily_summaries(ad_insights.get(a_id, [])))

            spend = total_spend
            imps = total_impressions
            clicks = total_clicks
            convs = total_conversions

            ctr = (clicks / imps * 100) if imps else 0
            cpc = (spend / clicks) if clicks else 0

            set_val(c, "daily_summaries", [{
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
            }])


        # -------------------------------------------------
        # EXTRACT EXPLICITLY SELECTED ENTITIES (IF ANY)
        # -------------------------------------------------
        selected_ids = set()
        
        # 1. From Config (Explicit Campaign Selection)
        if campaign_ids:
            for cid in campaign_ids:
                selected_ids.add(str(cid))

        # 2. From State (UI Selection)
        if isinstance(state.get("meta_ads_data"), list):
            for item in state["meta_ads_data"]:
                if isinstance(item, dict) and "id" in item:
                    # Collect the id of the selected ad/adset/campaign
                    selected_ids.add(str(item["id"]))

        # -------------------------------------------------
        # FILTER CAMPAIGNS (Keep ACTIVE + Explicitly Selected PAUSED ones)
        # -------------------------------------------------
        active_campaigns = []
        paused_campaigns = []
        
        for c in campaigns:
            c_id = get_id(c)
            is_active = (get_val(c, "status") == "ACTIVE")
            
            # Check if this campaign, or any of its adsets/ads, are explicitly selected
            is_explicitly_selected = (c_id in selected_ids)
            for s in get_val(c, "ad_sets", []):
                if get_id(s) in selected_ids:
                    is_explicitly_selected = True
                for a in get_val(s, "ads", []):
                    if get_id(a) in selected_ids:
                        is_explicitly_selected = True

            if is_active or is_explicitly_selected:
                active_campaigns.append(c)
            else:
                paused_campaigns.append(c)

        # FALLBACK: If NO active campaigns, take the most recent 10 paused ones
        # This prevents an "Empty Audit" for accounts with only paused campaigns.
        if not active_campaigns and paused_campaigns:
            logger.info(f"[AUDIT] No active campaigns found. Falling back to {min(10, len(paused_campaigns))} recent paused campaigns.")
            # Sort by created_time desc (if available) or just take top
            paused_campaigns.sort(key=lambda x: get_val(x, "created_time", ""), reverse=True)
            clean_data = paused_campaigns[:10]
            data_source_msg = f"Found 0 active, auditing {len(clean_data)} recently paused campaigns"
        else:
            clean_data = active_campaigns
            data_source_msg = f"Found {len(clean_data)} active campaigns"

        audit_logger.log_node_complete(
            node_name="fetch_data",
            output_data={
                "active_campaigns": len(active_campaigns),
                "paused_campaigns": len(paused_campaigns),
                "audited_count": len(clean_data),
                "source": "meta_api"
            },
            success=True
        )

        await status_logger.complete_step(data_source_msg)
        
        # Extract Account Config
        acct_details = data.get("account_details", {})
        currency = acct_details.get("currency", "USD")
        timezone = acct_details.get("timezone_name", "UTC")

        return {
            "meta_ads_data": clean_data,
            "ad_account_currency": currency,
            "ad_account_timezone": timezone,
            "account_budget_info": acct_details,
            # Pass original IDs for the demographics node to use
            "campaign_ids_all": [get_id(c) for c in campaigns],
            "adset_ids_all": [get_id(s) for s in ad_sets],
            "ad_ids_all": [get_id(a) for a in ads],
            "access_token": creds["token"], # temporary for demographics node
            # ✅ Pass demographics already fetched during full sync so the demographics
            # node can use them directly without a second redundant Meta API call.
            "audience_demographics_raw": data.get("audience_demographics", {}),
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

    user_tier_str = state.get("user_tier", "STARTER")
    user_currency = state.get("ad_account_currency", "INR")
    if "user_currency" in state and state["user_currency"]:
        user_currency = state["user_currency"]
        
    try:
        tier_enum = PlanTier(user_tier_str)
    except Exception:
        tier_enum = PlanTier.STARTER
        
    if user_currency == "USD":
        caps = _get_international_capabilities(tier_enum)
    else:
        caps = _get_india_capabilities(tier_enum)
        
    model_name = caps.get("model_text_primary", "unknown_model")
    mode = state.get("mode") or caps.get("audit_depth", "normal_audit")
    audit_logger = create_audit_logger(ad_account_id, user_id, mode, model_name)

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
            campaigns_in_state = state.get("meta_ads_data", [])
            campaign_ids_all = [get_id(c) for c in campaigns_in_state]
            adset_ids_all    = [get_id(s) for c in campaigns_in_state for s in c.get("ad_sets", [])]
            ad_ids_all       = [get_id(a) for c in campaigns_in_state for s in c.get("ad_sets", []) for a in s.get("ads", [])]

            logger.info(
                f"[DEMO] Extracted from state: campaigns={len(campaign_ids_all)}, "
                f"adsets={len(adset_ids_all)}, ads={len(ad_ids_all)}"
            )

            audit_logger.log_node_start(
                node_name="fetch_demographics",
                file_name="meta_ads_audit.py",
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

        # 4. Attach to meta_ads_data (Update the tree in state)
        # Note: state['meta_ads_data'] is Mutable, so we can update it in-place
        campaigns = state.get("meta_ads_data", [])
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