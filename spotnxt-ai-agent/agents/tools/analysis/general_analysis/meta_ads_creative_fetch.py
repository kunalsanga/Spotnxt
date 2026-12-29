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

    # Real API Fetch Logic
    # ----------------- DEBUGGING -----------------
    try:
        with open("debug_log.txt", "a", encoding="utf-8") as f:
            f.write(f"Creds Found: {bool(creds)}\n")
            f.write(f"Going to API Fetch...\n")
    except Exception:
        pass
    # ---------------------------------------------
    
    if audit_logger:
        audit_logger.log_decision("Fetch Mode", "META API (Credentials found)")
        audit_logger.log_processing_step("Fetching real creatives from Meta API...")
    
    logger.info("🔍 [DEBUG] Attempting Real API Fetch...")
    try:
        meta_service = MetaAdsService()
        campaign_ids = [str(c.get("fb_campaign_id") or c.get("id")) for c in raw_data if c.get("fb_campaign_id") or c.get("id")][:50]
        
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

        ads = await meta_service.fetch_ads_with_creatives(
            fb_account_id=creds.fb_account_id.replace("act_", ""),
            token=creds.access_token,
            campaign_ids=campaign_ids,
        )
        logger.info(f"🔍 [DEBUG] API returned {len(ads)} ads.")

        # ----------------- DEBUGGING -----------------
        try:
            with open("debug_log.txt", "a", encoding="utf-8") as f:
                f.write(f"API Returned Ads: {len(ads)}\n")
        except Exception:
            pass
        # ---------------------------------------------
        
        if audit_logger:
            audit_logger.log_processing_step(f"API returned {len(ads)} ads")
        
        # If API returns 0 ads, return empty list
        if not ads:
            if audit_logger:
                audit_logger.log_decision("API Result", "NO CREATIVES (0 ads from Meta API)")
            
            logger.warning("⚠️ [CREATIVE FETCH] Meta API returned 0 ads - no creatives to analyze")
            
            if audit_logger:
                audit_logger.log_node_complete(
                    node_name="fetch_creatives",
                    output_data={"creatives_count": 0, "source": "meta_api", "message": "No ads in account"},
                    success=True
                )
            return {"creatives": []}
            
        # Process Real Data
        creatives = []
        for ad in ads:
            # Check for website URL in multiple places
            website_url = None
            
            # Debugging: Log all potential URL fields
            if audit_logger:
                logger.debug(f"🔍 [URL DEBUG] Ad '{ad.get('name')}':")
                logger.debug(f"   - link_url: {ad.get('link_url')}")
                if ad.get("object_story_spec"):
                    oss = ad["object_story_spec"]
                    if oss.get("link_data"):
                        logger.debug(f"   - oss.link_data.link: {oss['link_data'].get('link')}")
                        logger.debug(f"   - oss.link_data.call_to_action.value.link: {oss['link_data'].get('call_to_action', {}).get('value', {}).get('link')}")
                    if oss.get("video_data"):
                        logger.debug(f"   - oss.video_data.call_to_action.value.link: {oss['video_data'].get('call_to_action', {}).get('value', {}).get('link')}")
            
            # ---------------------------------------------
            # URL EXTRACTION LOGIC (IMPROVED)
            # ---------------------------------------------
            
            # ---------------------------------------------
            # URL EXTRACTION LOGIC (IMPROVED - DEEP SEARCH)
            # ---------------------------------------------
            
            # Helper to validate URL quality
            def is_valid_content_url(url):
                if not url: return False
                # Reject generic fb.me/ root or tracking-only links that fail
                if url.strip().rstrip("/") in ["http://fb.me", "https://fb.me"]:
                    return False
                return True

            # Helper for Deep Search
            def find_url_in_dict(d, keys_to_check=["link", "website_url", "url", "link_url", "website"]):
                """Recursively searches for a valid URL in a dictionary."""
                for k, v in d.items():
                    if k in keys_to_check and isinstance(v, str) and is_valid_content_url(v):
                        return v
                    if isinstance(v, dict):
                        found = find_url_in_dict(v, keys_to_check)
                        if found: return found
                    if isinstance(v, list):
                        for item in v:
                            if isinstance(item, dict):
                                found = find_url_in_dict(item, keys_to_check)
                                if found: return found
                return None

            # 1. Direct link_url field
            if is_valid_content_url(ad.get("link_url")):
                website_url = ad.get("link_url")
            
            # 2. Check object_story_spec -> link_data -> link OR call_to_action
            elif ad.get("object_story_spec") and ad["object_story_spec"].get("link_data"):
                link_data = ad["object_story_spec"]["link_data"]
                # A: Direct link
                if is_valid_content_url(link_data.get("link")):
                    website_url = link_data.get("link")
                # B: Call To Action inside link_data
                elif link_data.get("call_to_action") and is_valid_content_url(link_data["call_to_action"].get("value", {}).get("link")):
                    website_url = link_data["call_to_action"]["value"].get("link")
            
            # 3. Check video_data -> call_to_action -> value -> link
            elif ad.get("object_story_spec") and ad["object_story_spec"].get("video_data"):
                video_data = ad["object_story_spec"]["video_data"]
                if video_data.get("call_to_action") and video_data["call_to_action"].get("value") and is_valid_content_url(video_data["call_to_action"]["value"].get("link")):
                     website_url = video_data["call_to_action"]["value"].get("link")

            # 4. Check photo_data (Static Image Ads)
            elif not website_url and ad.get("object_story_spec") and ad["object_story_spec"].get("photo_data"):
                photo_data = ad["object_story_spec"]["photo_data"]
                # In photo_data, CTA is often nested similarly
                if photo_data.get("call_to_action") and photo_data["call_to_action"].get("value") and is_valid_content_url(photo_data["call_to_action"]["value"].get("link")):
                     website_url = photo_data["call_to_action"]["value"].get("link")

            # 5. Check template_data (Dynamic Ads)
            elif not website_url and ad.get("object_story_spec") and ad["object_story_spec"].get("template_data"):
                td = ad["object_story_spec"]["template_data"]
                if td.get("call_to_action") and td["call_to_action"].get("value") and is_valid_content_url(td["call_to_action"]["value"].get("link")):
                    website_url = td["call_to_action"]["value"].get("link")

            # 6. Check top-level CTA in object_story_spec
            elif not website_url and ad.get("object_story_spec") and ad["object_story_spec"].get("call_to_action"):
                cta = ad["object_story_spec"]["call_to_action"]
                if cta.get("value") and is_valid_content_url(cta["value"].get("link")):
                    website_url = cta["value"].get("link")

            # 7. Check asset_feed_spec (For Advantage+ / Dynamic Creative)
            if not website_url and ad.get("asset_feed_spec"):
                # This structure is complex: link_urls -> [ {website_url: ...} ]
                afs = ad["asset_feed_spec"]
                link_urls = afs.get("link_urls", [])
                if link_urls and isinstance(link_urls, list) and len(link_urls) > 0:
                    first_link = link_urls[0]
                    if is_valid_content_url(first_link.get("website_url")):
                        website_url = first_link.get("website_url")

            # 5. Deep Search Fallback (If everything else fails)
            if not website_url:
                # Search entire 'object_story_spec' if it exists
                if ad.get("object_story_spec"):
                    website_url = find_url_in_dict(ad["object_story_spec"])
                
                # If still not found, search entire ad object (risky but necessary)
                if not website_url:
                    # Exclude 'preview_shareable_link' from this search to avoid preview links
                    ad_copy = ad.copy()
                    ad_copy.pop("preview_shareable_link", None)
                    website_url = find_url_in_dict(ad_copy)
                    if website_url and audit_logger:
                         logger.debug(f"   - Found URL via Deep Search: {website_url}")

            # 6. Check Child Attachments (Carousel) inside object_story_spec
            if not website_url and ad.get("object_story_spec"):
                 oss = ad["object_story_spec"]
                 link_data = oss.get("link_data", {})
                 child_attachments = link_data.get("child_attachments", [])
                 
                 for child in child_attachments:
                     possible_url = child.get("link")
                     if is_valid_content_url(possible_url):
                         website_url = possible_url
                         if audit_logger:
                             logger.debug(f"   - Found better URL in child_attachment: {website_url}")
                         break # Found a good one, stop looking

            # 5. Check 'caption' (Display Link)
            if not website_url and ad.get("object_story_spec"):
                 oss = ad["object_story_spec"]
                 if oss.get("link_data") and oss["link_data"].get("caption"):
                     caption = oss["link_data"].get("caption")
                     # Simple check if caption looks like a domain (has dot, no spaces)
                     if caption and "." in caption and " " not in caption:
                         # Append protocol if missing
                         if not caption.startswith("http"):
                             caption = f"https://{caption}"
                         website_url = caption
                         if audit_logger:
                            logger.debug(f"   - Used Display Link (caption) as URL: {website_url}")

            # 6. Fallback: Regex Search in Message (Body Text)
            # This catches URLs dropped in the primary text (e.g. "Visit spotnxt.com!")
            if not website_url and ad.get("object_story_spec"):
                oss = ad["object_story_spec"]
                message = ""
                if oss.get("link_data"):
                    message = oss["link_data"].get("message", "")
                elif oss.get("video_data"):
                    message = oss["video_data"].get("message", "")
                
                if message:
                    # Regex to find urls
                    urls = re.findall(r'(https?://[^\s]+)', message)
                    if urls:
                        website_url = urls[0]
                        if audit_logger:
                            logger.debug(f"   - Extracted URL from ad copy (message): {website_url}")
            
            # Final check - if URL is still fb.me root, unset it to avoid 400 errors downstream
            if website_url and website_url.strip().rstrip("/") in ["http://fb.me", "https://fb.me"]:
                website_url = None

            # ---------------------------------------------
            # AD CONTENT NORMALIZATION (TEXT & MEDIA)
            # ---------------------------------------------
            body = ""
            headline = ""
            
            if ad.get("object_story_spec"):
                oss = ad["object_story_spec"]
                # A: Link Data
                if oss.get("link_data"):
                    ld = oss["link_data"]
                    body = ld.get("message", "")
                    headline = ld.get("name", "")
                # B: Video Data
                elif oss.get("video_data"):
                    vd = oss["video_data"]
                    body = vd.get("message", "")
                    headline = vd.get("name", "")
                # C: Template Data (Dynamic)
                elif oss.get("template_data"):
                    td = oss["template_data"]
                    body = td.get("message", "")
                    headline = td.get("name", "")
            
            # D: Asset Feed Spec (Dynamic Creative)
            if not body and ad.get("asset_feed_spec"):
                afs = ad["asset_feed_spec"]
                bodies = afs.get("bodies", [])
                if bodies: body = bodies[0].get("text", "")
                
                headlines = afs.get("headlines", [])
                if headlines: headline = headlines[0].get("text", "")

            ad["body"] = body
            ad["headline"] = headline
            
            # Ensure top-level image/thumbnail for OCR
            ad["image_url"] = ad.get("image_url") or ad.get("thumbnail_url") or (ad.get("object_story_spec", {}).get("link_data", {}).get("image_url"))
            
            # --- VIDEO URL FALLBACK ---
            # If video_url was not resolved (source API returned null), try video_data thumbnail
            if not ad.get("video_url") and ad.get("video_id"):
                oss = ad.get("object_story_spec", {})
                video_data = oss.get("video_data", {})
                # video_data.image_url is the video's poster/thumbnail image
                thumbnail = video_data.get("image_url")
                if thumbnail:
                    ad["image_url"] = thumbnail  # Use thumbnail as fallback for analysis
                    logger.info(f"📹 [VIDEO FALLBACK] Using video thumbnail for ad '{ad.get('name')}': {thumbnail[:80]}...")
                else:
                    logger.warning(f"⚠️ [VIDEO FALLBACK] No video_url AND no thumbnail for ad '{ad.get('name')}' (video_id={ad.get('video_id')})")
            
            # --- ASSET FEED SPEC FALLBACK (Dynamic Creative / Advantage+ Ads) ---
            if not ad.get("image_url") and not ad.get("video_url"):
                afs = ad.get("asset_feed_spec", {})
                images = afs.get("images", [])
                if images and isinstance(images, list) and len(images) > 0:
                    first_img = images[0]
                    img_url = first_img.get("url") or first_img.get("url_tags")
                    if img_url:
                        ad["image_url"] = img_url
                        logger.info(f"🖼️ [AFS FALLBACK] Using asset_feed_spec image for ad '{ad.get('name')}': {img_url[:80]}...")
                    else:
                        logger.info(f"🖼️ [AFS FALLBACK] asset_feed_spec.images found but no URL for ad '{ad.get('name')}'. Keys: {list(first_img.keys())}")
                elif not images:
                    # Try asset_feed_spec.videos if no images
                    videos = afs.get("videos", [])
                    if videos and isinstance(videos, list) and len(videos) > 0:
                        vid_thumb = videos[0].get("thumbnail_url")
                        if vid_thumb:
                            ad["image_url"] = vid_thumb
                            logger.info(f"📹 [AFS FALLBACK] Using asset_feed_spec video thumbnail for ad '{ad.get('name')}'")


            # Add to creative object for downstream use
            ad["website_url"] = website_url
            
            # Ensure ad_id and ad_name are available for insight generator
            ad["ad_id"] = ad.get("id")
            ad["ad_name"] = ad.get("name")
            
            # --- MERGE PERFORMANCE METRICS FROM STATE ---
            # The API fetch gets creative assets, but we need metrics (CTR, Spend) from the campaign data in state.
            
            matched_metrics = None
            
            # Helper to find metrics for this ad in the raw_data
            for campaign in raw_data:
                for adset in campaign.get("ad_sets", []):
                    for existing_ad in adset.get("ads", []):
                        if str(existing_ad.get("id")) == str(ad.get("id")):
                            # Calculate aggregated metrics from daily summaries
                            summaries = existing_ad.get("daily_summaries", [])
                            
                            # Default to 0 values
                            total_spend = 0.0
                            total_impressions = 0
                            total_clicks = 0
                            calculated_ctr = 0.0
                            
                            if summaries:
                                total_spend = sum(float(s.get("spend") or 0) for s in summaries)
                                total_impressions = sum(int(s.get("impressions") or 0) for s in summaries)
                                total_clicks = sum(int(s.get("clicks") or 0) for s in summaries)
                                calculated_ctr = (total_clicks / total_impressions * 100) if total_impressions > 0 else 0.0
                            
                            # Always set metrics, even if 0
                            matched_metrics = {
                                "spend": total_spend,
                                "impressions": total_impressions,
                                "clicks": total_clicks,
                                "ctr": calculated_ctr,
                                "frequency": 0.0
                            }
                            break
                    if matched_metrics: break
                if matched_metrics: break
            
            # Apply metrics if found, otherwise default to safe values (don't assume 0.0 unless confirmed)
            if matched_metrics:
                ad.update(matched_metrics)
                if audit_logger:
                    logger.debug(f"   - Merged Metrics for {ad['ad_name']}: CTR={matched_metrics['ctr']:.2f}%")
            else:
                # If we can't find metrics, we shouldn't assume failure.
                # But Deep Analysis needs *something*. 
                # If we don't have data, we leave it absent so rules skip it? 
                # OR we default to 0? Defaulting to 0 is dangerous as it triggers "Banner Blindness".
                # Best to leave it absent if unknown.
                pass

            creatives.append(ad)
        
        if audit_logger:
            audit_logger.log_node_complete(
                node_name="fetch_creatives",
                output_data={
                    "creatives_count": len(creatives),
                    "source": "meta_api",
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
