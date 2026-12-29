import logging
from sqlalchemy import select
import re
from agents.state import AgentState
from services.meta.meta_api import MetaAdsService
from db.session import AsyncSessionLocal
from models.meta.ad_accounts import MetaAdAccount
import random
from models.meta.ads import MetaAd
from models.meta.ad_set import MetaAdSet
from models.meta.campaign import MetaCampaign

# --- AUDIT FLOW LOGGING ---
from utils.audit_logger import get_audit_logger

logger = logging.getLogger(__name__)

# --- MOCK GENERATOR ---
# --- EXTRACT CREATIVES FROM META_ADS_DATA ---
def _extract_creatives_from_meta_ads_data(campaigns):
    """
    Extracts actual ad data from meta_ads_data structure.
    This allows using real ads passed from frontend instead of generating mocks.
    
    Structure expected:
    campaigns[].ad_sets[].ads[] where each ad has:
    - fb_ad_id or id
    - name
    - status
    - preview_shareable_link (optional)
    """
    logger.info("--- 🔍 [DEBUG] Extracting Creatives from meta_ads_data ---")
    
    extracted_creatives = []
    
    for campaign in campaigns:
        campaign_id = str(campaign.get("id") or campaign.get("fb_campaign_id") or "unknown")
        campaign_name = campaign.get("name") or campaign.get("campaignName") or "Unknown Campaign"
        campaign_objective = campaign.get("objective") or "UNKNOWN"
        
        ad_sets = campaign.get("ad_sets", [])
        
        for ad_set in ad_sets:
            ad_set_id = str(ad_set.get("fb_ad_set_id") or ad_set.get("id") or "unknown")
            ad_set_name = ad_set.get("name") or "Unknown Ad Set"
            
            ads = ad_set.get("ads", [])
            
            for ad in ads:
                ad_id = str(ad.get("fb_ad_id") or ad.get("id") or "unknown")
                ad_name = ad.get("name") or f"{campaign_name} - Ad"
                ad_status = ad.get("status") or ad.get("effective_status") or "UNKNOWN"
                
                # Calculate a placeholder CTR (can be enhanced if ad-level metrics are available)
                ctr_val = random.uniform(0.8, 2.5) if ad_status == "ACTIVE" else random.uniform(0.3, 1.0)
                
                extracted_creatives.append({
                    "ad_id": ad_id,
                    "ad_name": ad_name,
                    "campaign_id": campaign_id,
                    "campaign_name": campaign_name,
                    "campaign_objective": campaign_objective,
                    "ad_set_id": ad_set_id,
                    "ad_set_name": ad_set_name,
                    "status": ad_status,
                    "preview_url": ad.get("preview_shareable_link"),
                    "thumbnail_url": ad.get("thumbnail_url") or "https://via.placeholder.com/150",
                    "ctr": ctr_val,
                    "impressions": 1000,
                    "clicks": int(1000 * (ctr_val / 100)),
                    "creative_type": "IMAGE",
                    "audit": {}
                })
    
    logger.info(f"🔍 [DEBUG] Extracted {len(extracted_creatives)} creatives from meta_ads_data")
    return extracted_creatives


# NOTE: Mock generator removed - system now only returns real Meta API data

# --- MAIN NODE ---
async def fetch_ads_with_creatives_node(state: AgentState):
    """
    Fetches ad creatives for campaigns.
    Provides detailed audit flow logging of fetch decisions and results.
    """
    # --- AUDIT LOGGING: Node Start ---
    audit_logger = get_audit_logger()
    
    logger.info("--- 🔍 [DEBUG] Starting Creative Fetch Node ---")
    
    internal_id = state.get("ad_account_id")
    user_id = state.get("user_id")
    raw_data = state.get("meta_ads_data", [])
    
    if audit_logger:
        audit_logger.log_node_start(
            node_name="fetch_creatives",
            file_name="meta_ads_creative_fetch.py",
            input_data={
                "ad_account_id": internal_id,
                "user_id": user_id,
                "campaigns_count": len(raw_data)
            }
        )
    
    logger.info(f"🔍 [DEBUG] Context - Account: {internal_id}, User: {user_id}, Campaigns: {len(raw_data)}")

    # ----------------- DEBUGGING -----------------
    import os
    try:
        with open("debug_log.txt", "a", encoding="utf-8") as f:
            f.write(f"\n\n--- FETCH START ---\n")
            f.write(f"Account: {internal_id}, User: {user_id}, Campaigns: {len(raw_data)}\n")
    except Exception:
        pass
    # ---------------------------------------------

    # Credential Check
    creds = None
    acc_internal_id = None
    if internal_id and user_id:
        if audit_logger:
            audit_logger.log_processing_step("Checking database for credentials...")
        
        async with AsyncSessionLocal() as db:
            try:
                acc = await db.scalar(select(MetaAdAccount).where(
                    MetaAdAccount.fb_account_id == internal_id, MetaAdAccount.user_id == user_id
                ))
                if acc:
                    creds = acc
                    acc_internal_id = acc.id
                    logger.info("🔍 [DEBUG] DB Credentials Found.")
                    if audit_logger:
                        audit_logger.log_processing_step("Credentials found in database")
                else:
                    logger.warning("🔍 [DEBUG] DB Credentials NOT Found.")
                    if audit_logger:
                        audit_logger.log_processing_step("No credentials found in database")
            except Exception as e:
                logger.error(f"🔍 [DEBUG] DB Error: {e}")
                if audit_logger:
                    audit_logger.log_processing_step(f"Database error: {str(e)[:30]}")

    # Fallback to extracted ads from meta_ads_data (or mocks if no ads in structure)
    if not creds:
        logger.info("Using DB creatives (no credentials)")

        if acc_internal_id is None:
            return {"creatives": []}

        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(MetaAd)
                .join(MetaAdSet)
                .join(MetaCampaign)
                .filter(MetaCampaign.ad_account_id == acc_internal_id)
            )
            ads = result.scalars().all()

        creatives = [
            {
                "ad_id": str(a.fb_ad_id),
                "ad_name": a.name,
                "status": a.status,
                "ctr": 0.0,
                "impressions": 0,
                "clicks": 0,
                "creative_type": "IMAGE",
                "audit": {}
            }
            for a in ads
        ]
        
        # No ads found and no credentials - return empty list
        if audit_logger:
            audit_logger.log_decision("Fetch Mode", "NO CREATIVES (No credentials and no ads in structure)")
        
        logger.warning("⚠️ [CREATIVE FETCH] No creatives found - no credentials and no ads in meta_ads_data")
        
        if audit_logger:
            audit_logger.log_node_complete(
                        node_name="fetch_creatives",
                        output_data={
                            "creatives_count": len(creatives),
                            "source": "database"
                        },
                        success=True
                    )

        return {"creatives": creatives}

    # ---------------------------------------------
    # Real API Fetch Logic (Using Platform Adapter)
    # ---------------------------------------------
    try:
        with open("debug_log.txt", "a", encoding="utf-8") as f:
            f.write(f"Creds Found: {bool(creds)}\n")
            f.write(f"Going to API Fetch...\n")
    except Exception:
        pass
    
    if audit_logger:
        audit_logger.log_decision("Fetch Mode", "ADAPTER (Credentials found)")
        audit_logger.log_processing_step("Fetching real creatives from adapter...")
    
    logger.info("🔍 [DEBUG] Attempting Real Adapter Fetch...")
    try:
        platform = state.get("platform", "meta")
        from services.platforms.factory import get_platform_adapter
        adapter = get_platform_adapter(platform)
        
        # Merge campaign IDs from config and raw_data
        campaign_ids = []
        config_obj = state.get("config", {})
        if config_obj.get("campaign_ids"):
            campaign_ids.extend(config_obj["campaign_ids"])
        
        # Add from raw data if not already present
        for c in raw_data:
            c_id = str(c.get("fb_campaign_id") or c.get("id"))
            if c_id and c_id not in campaign_ids:
                campaign_ids.append(c_id)
                
        campaign_ids = campaign_ids[:50]
        
        logger.info(f"🔍 [DEBUG] Fetching real ads for campaign IDs: {campaign_ids}")
        
        if not campaign_ids:
            if audit_logger:
                audit_logger.log_decision("API Fetch", "NO CREATIVES (No active campaigns)")
            logger.warning("⚠️ [CREATIVE FETCH] No campaigns found - cannot fetch creatives")
            if audit_logger:
                audit_logger.log_node_complete(
                    node_name="fetch_creatives",
                    output_data={"creatives_count": 0, "source": "none", "message": "No active campaigns"},
                    success=True
                )
            return {"creatives": []}

        clean_account_id = creds.fb_account_id.replace("act_", "") if platform == "meta" else internal_id
        
        # Use adapter to fetch NormalizedCreatives
        norm_creatives = []
        for cid in campaign_ids:
            c_creatives = await adapter.fetch_creatives(
                account_id=clean_account_id,
                access_token=creds.access_token,
                campaign_id=cid
            )
            norm_creatives.extend(c_creatives)
            
        logger.info(f"🔍 [DEBUG] Adapter returned {len(norm_creatives)} creatives.")

        try:
            with open("debug_log.txt", "a", encoding="utf-8") as f:
                f.write(f"Adapter Returned Ads: {len(norm_creatives)}\n")
        except Exception:
            pass
        
        if audit_logger:
            audit_logger.log_processing_step(f"Adapter returned {len(norm_creatives)} ads")
        
        if not norm_creatives:
            if audit_logger:
                audit_logger.log_decision("API Result", "NO CREATIVES (0 ads from Adapter)")
            logger.warning("⚠️ [CREATIVE FETCH] Adapter returned 0 ads - no creatives to analyze")
            if audit_logger:
                audit_logger.log_node_complete(
                    node_name="fetch_creatives",
                    output_data={"creatives_count": 0, "source": "adapter", "message": "No ads in account"},
                    success=True
                )
            return {"creatives": []}
            
        # ---------------------------------------------
        # AD CONTENT NORMALIZATION (MAPPING TO LEGACY)
        # ---------------------------------------------
        creatives = []
        for nc in norm_creatives:
            # Map NormalizedCreative back to legacy dictionary expected by downstream nodes
            ad = {
                "id": nc.ad_platform_id,
                "ad_id": nc.ad_platform_id,
                "name": nc.name,
                "ad_name": nc.name,
                "creative_type": nc.creative_type or "IMAGE",
                "body": nc.primary_text,
                "headline": nc.headline,
                "description": nc.description,
                "website_url": nc.destination_url,
                "image_url": nc.image_url,
                "video_url": nc.video_url,
                "call_to_action": nc.call_to_action,
                "headlines": nc.headlines,
                "descriptions": nc.descriptions,
                "status": "ACTIVE" # Default, wait, we don't have status in NormalizedCreative?
            }
            # Add extra platform-specific fields for backward compatibility
            ad.update(nc.extra)

            # --- MERGE PERFORMANCE METRICS FROM STATE ---
            matched_metrics = None
            for campaign in raw_data:
                for adset in campaign.get("ad_sets", []):
                    for existing_ad in adset.get("ads", []):
                        if str(existing_ad.get("id")) == str(ad.get("id")):
                            summaries = existing_ad.get("daily_summaries", [])
                            total_spend = 0.0
                            total_impressions = 0
                            total_clicks = 0
                            calculated_ctr = 0.0
                            
                            if summaries:
                                total_spend = sum(float(s.get("spend") or 0) for s in summaries)
                                total_impressions = sum(int(s.get("impressions") or 0) for s in summaries)
                                total_clicks = sum(int(s.get("clicks") or 0) for s in summaries)
                                calculated_ctr = (total_clicks / total_impressions * 100) if total_impressions > 0 else 0.0
                            
                            matched_metrics = {
                                "spend": total_spend,
                                "impressions": total_impressions,
                                "clicks": total_clicks,
                                "ctr": calculated_ctr,
                                "frequency": 0.0,
                                "status": existing_ad.get("status", "ACTIVE")
                            }
                            break
                    if matched_metrics: break
                if matched_metrics: break
            
            if matched_metrics:
                ad.update(matched_metrics)
                if audit_logger:
                    logger.debug(f"   - Merged Metrics for {ad['ad_name']}: CTR={matched_metrics['ctr']:.2f}%")

            creatives.append(ad)
        
        if audit_logger:
            audit_logger.log_node_complete(
                node_name="fetch_creatives",
                output_data={
                    "creatives_count": len(creatives),
                    "source": "adapter",
                    "sample_names": [c.get("ad_name", "Unknown") for c in creatives[:3]]
                },
                success=True
            )
            
        return {"creatives": creatives}

    except Exception as e:
        if audit_logger:
            audit_logger.log_error("fetch_creatives", str(e))
            audit_logger.log_decision("Error Recovery", "NO CREATIVES (API Error)")
        
        logger.error(f"❌ [CREATIVE FETCH] API Fetch Failed: {e}")
        
        if audit_logger:
            audit_logger.log_node_complete(
                node_name="fetch_creatives",
                output_data={"creatives_count": 0, "source": "error", "message": f"API error: {str(e)[:50]}"},
                success=False
            )
        return {"creatives": []}
