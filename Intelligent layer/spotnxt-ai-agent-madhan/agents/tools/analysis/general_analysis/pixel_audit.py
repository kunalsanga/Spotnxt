# agents/tools/analysis/pixel_audit.py

import logging
from typing import Dict, Any, List
from datetime import datetime, timezone
from langchain_core.runnables import RunnableConfig
from agents.state import AgentState
from agents.utils import get_task_logger
from services.meta.meta_api import MetaAdsService
from db.session import AsyncSessionLocal

logger = logging.getLogger(__name__)
meta_service = MetaAdsService()

# Standard Meta events that should ideally be tracked
RECOMMENDED_STANDARD_EVENTS = [
    "PageView", "ViewContent", "AddToCart", "InitiateCheckout", 
    "Purchase", "Lead", "CompleteRegistration", "Search"
]

# Events critical for e-commerce tracking
ECOMMERCE_ESSENTIAL_EVENTS = ["PageView", "ViewContent", "AddToCart", "Purchase"]

# Events critical for lead generation
LEADGEN_ESSENTIAL_EVENTS = ["PageView", "Lead", "CompleteRegistration"]


def _calculate_days_since(iso_timestamp: str) -> int:
    """Calculate days since a given ISO timestamp."""
    if not iso_timestamp:
        return -1
    try:
        # Handle various timestamp formats
        if 'T' in iso_timestamp:
            last_fire = datetime.fromisoformat(iso_timestamp.replace('Z', '+00:00'))
        else:
            last_fire = datetime.strptime(iso_timestamp, "%Y-%m-%d %H:%M:%S")
            last_fire = last_fire.replace(tzinfo=timezone.utc)
        
        now = datetime.now(timezone.utc)
        delta = now - last_fire
        return delta.days
    except Exception as e:
        logger.warning(f"Failed to parse timestamp {iso_timestamp}: {e}")
        return -1


def _analyze_pixel_health(pixel: Dict, event_stats: List[Dict]) -> Dict[str, Any]:
    """Analyze a single pixel's health based on its data and events."""
    
    pixel_id = pixel.get("id", "Unknown")
    pixel_name = pixel.get("name", "Unnamed Pixel")
    is_unavailable = pixel.get("is_unavailable", False)
    last_fired_time = pixel.get("last_fired_time")
    
    issues = []
    recommendations = []
    health_score = 100
    
    # 1. Check if pixel is unavailable
    if is_unavailable:
        issues.append("Pixel is marked as unavailable")
        recommendations.append("Check pixel installation on your website")
        health_score -= 50
    
    # 2. Check last fire time
    days_since_fire = _calculate_days_since(last_fired_time)
    if days_since_fire == -1:
        issues.append("No firing data available")
        recommendations.append("Verify pixel is installed correctly on your website")
        health_score -= 30
    elif days_since_fire > 7:
        issues.append(f"Pixel hasn't fired in {days_since_fire} days")
        recommendations.append("Check if pixel code is still present on your website")
        health_score -= 25
    elif days_since_fire > 2:
        issues.append(f"Pixel activity is low (last fired {days_since_fire} days ago)")
        health_score -= 10
    
    # 3. Analyze events
    event_stats_parsed = []
    standard_events_found = []
    
    for stat in event_stats:
        event_name = stat.get("event", stat.get("event_name", "Unknown"))
        count = int(stat.get("count") or stat.get("value") or 0)
        
        # Check if it's a standard event
        is_standard = event_name in RECOMMENDED_STANDARD_EVENTS
        if is_standard:
            standard_events_found.append(event_name)
        
        event_stats_parsed.append({
            "event_name": event_name,
            "count": count,
            "is_standard": is_standard
        })
    
    # 4. Check for missing recommended events
    missing_events = [e for e in ECOMMERCE_ESSENTIAL_EVENTS if e not in standard_events_found]
    
    if not standard_events_found:
        issues.append("No standard events are firing")
        recommendations.append("Implement at least PageView, ViewContent, and Purchase events")
        health_score -= 30
    elif len(missing_events) > 2:
        issues.append(f"Missing {len(missing_events)} essential events: {', '.join(missing_events[:3])}")
        recommendations.append(f"Add tracking for: {', '.join(missing_events)}")
        health_score -= 15
    elif missing_events:
        recommendations.append(f"Consider adding: {', '.join(missing_events)}")
        health_score -= 5
    
    # 5. Check PageView specifically
    if "PageView" not in standard_events_found:
        issues.append("PageView event is not firing")
        recommendations.append("PageView is the foundation - ensure it fires on all pages")
        health_score -= 20
    
    # 6. Determine CAPI status (heuristic based on event diversity)
    capi_status = "Unknown"
    if len(event_stats_parsed) > 5 and "Purchase" in standard_events_found:
        capi_status = "Likely Active"
    elif len(event_stats_parsed) > 2:
        capi_status = "Browser Only (Recommended: Add CAPI)"
        recommendations.append("Implement Conversions API for better tracking accuracy")
    else:
        capi_status = "Limited Data"
    
    # Ensure health score stays in bounds
    health_score = max(0, min(100, health_score))
    
    # Determine if healthy
    is_healthy = health_score >= 60 and not is_unavailable and days_since_fire <= 7
    
    return {
        "pixel_id": pixel_id,
        "pixel_name": pixel_name,
        "is_healthy": is_healthy,
        "last_fired_time": last_fired_time,
        "days_since_last_fire": days_since_fire if days_since_fire >= 0 else None,
        "event_stats": event_stats_parsed,
        "standard_events_found": standard_events_found,
        "missing_recommended_events": missing_events,
        "capi_status": capi_status,
        "health_score": health_score,
        "issues": issues,
        "recommendations": recommendations
    }


async def pixel_audit_node(state: AgentState, config: RunnableConfig) -> Dict[str, Any]:
    """
    Fetches and analyzes Meta Pixel health for the ad account.
    
    This node:
    1. Fetches all pixels associated with the ad account
    2. Gets event statistics for each pixel
    3. Analyzes health based on firing status and event coverage
    4. Returns structured pixel audit data
    """
    # --- AUDIT FLOW LOGGING ---
    from utils.audit_logger import get_audit_logger
    audit_logger = get_audit_logger()
    
    status_logger = get_task_logger(config)
    await status_logger.start_step("Fetching Pixel Data")
    
    logger.info("--- 🎯 [DEBUG] Starting Pixel Audit ---")
    
    ad_account_id = state.get("ad_account_id", "")
    platform = state.get("platform", "meta")
    
    if platform != "meta":
        if audit_logger:
            audit_logger.log_decision("Validation", f"SKIP - Pixel audit not implemented for {platform}")
            audit_logger.log_node_complete(node_name="fetch_pixel_data", success=True)
        await status_logger.complete_step(f"Skipped - Pixel audit not applicable for {platform.capitalize()}")
        return {"pixel_data": {"error": f"Pixel tracking analysis not supported for {platform} yet", "pixels": []}}
    
    if audit_logger:
        audit_logger.log_node_start(
            node_name="fetch_pixel_data",
            file_name="pixel_audit.py",
            input_data={
                "ad_account_id": ad_account_id
            }
        )
    
    if not ad_account_id:
        if audit_logger:
            audit_logger.log_decision("Validation", "SKIP - No ad account ID")
            audit_logger.log_node_complete(
                node_name="fetch_pixel_data",
                output_data={"error": "No ad account ID"},
                success=True
            )
        logger.warning("🎯 [DEBUG] No ad_account_id in state, skipping pixel audit")
        await status_logger.complete_step("Skipped - No ad account")
        return {"pixel_data": {"error": "No ad account ID provided", "pixels": []}}
    
    # Get access token from database
    if audit_logger:
        audit_logger.log_processing_step("Fetching credentials from database...")
    
    try:
        async with AsyncSessionLocal() as db:
            from sqlalchemy import select
            from models.meta.ad_accounts import MetaAdAccount
            
            # Use fb_account_id since ad_account_id from state is an 'act_' string
            result = await db.execute(
                select(MetaAdAccount).where(
                    MetaAdAccount.fb_account_id == ad_account_id
                )
            )
            account = result.scalar_one_or_none()
            
            if not account:
                if audit_logger:
                    audit_logger.log_decision("Database Lookup", "SKIP - Account not found")
                    audit_logger.log_node_complete(node_name="fetch_pixel_data", success=True)
                logger.warning(f"🎯 [DEBUG] No ad account found with ID {ad_account_id}")
                await status_logger.complete_step("Skipped - Account not found")
                return {"pixel_data": {"error": "Ad account not found", "pixels": []}}
            
            if not account.access_token:
                if audit_logger:
                    audit_logger.log_decision("Credentials", "SKIP - No access token")
                    audit_logger.log_node_complete(node_name="fetch_pixel_data", success=True)
                logger.warning(f"🎯 [DEBUG] No access token for account {ad_account_id}")
                await status_logger.complete_step("Skipped - No access token")
                return {"pixel_data": {"error": "No access token available", "pixels": []}}
            
            access_token = account.access_token
            # Use the fb_account_id for API calls (without 'act_' prefix)
            fb_account_id = account.fb_account_id.replace("act_", "") if account.fb_account_id else ""
            
            if audit_logger:
                audit_logger.log_processing_step(f"Credentials found for FB Account: {fb_account_id[:6]}...")
            
    except Exception as e:
        if audit_logger:
            audit_logger.log_error("fetch_pixel_data", str(e))
            audit_logger.log_node_complete(node_name="fetch_pixel_data", success=False)
        logger.error(f"🎯 [DEBUG] Database error: {e}")
        await status_logger.complete_step("Failed - Database error")
        return {"pixel_data": {"error": str(e), "pixels": []}}
    
    # Fetch pixels for the ad account
    if audit_logger:
        audit_logger.log_processing_step("Calling Meta API for pixel data...")
    
    logger.info(f"🎯 [DEBUG] Fetching pixels for account {fb_account_id}")
    try:
        pixels = await meta_service.get_ad_account_pixels(fb_account_id, access_token)
    except Exception as e:
        logger.error(f"🎯 [DEBUG] Failed to fetch pixels from Meta API: {e}")
        if audit_logger:
            audit_logger.log_error("fetch_pixel_data", f"Failed to fetch pixels: {e}")
            audit_logger.log_node_complete(
                node_name="fetch_pixel_data",
                output_data={"error": str(e)},
                success=False
            )
        await status_logger.complete_step("Failed to fetch pixel data")
        return {
            "pixel_data": {
                "error": "Missing permissions or Meta API error while fetching pixel data",
                "pixels": [],
                "primary_pixel": None,
                "issues": ["Failed to retrieve Meta Pixel data (Check permissions)"],
                "recommendations": ["Ensure your ad account has permission to view pixels."]
            }
        }
    
    if not pixels:
        if audit_logger:
            audit_logger.log_decision("Pixels Found", "NONE - No pixels configured")
            audit_logger.log_node_complete(
                node_name="fetch_pixel_data",
                output_data={"total_pixels": 0, "recommendation": "Create Meta Pixel"},
                success=True
            )
        logger.info("🎯 [DEBUG] No pixels found for this ad account")
        await status_logger.complete_step("No pixels found")
        return {
            "pixel_data": {
                "message": "No Meta Pixels found for this ad account",
                "pixels": [],
                "primary_pixel": None,
                "issues": ["No Meta Pixel configured for this ad account"],
                "recommendations": ["Create and install a Meta Pixel to enable conversion tracking"]
            }
        }
    
    if audit_logger:
        audit_logger.log_processing_step(f"Found {len(pixels)} pixel(s), analyzing health...")
    
    logger.info(f"🎯 [DEBUG] Found {len(pixels)} pixel(s)")
    
    # Analyze each pixel
    analyzed_pixels = []
    for pixel in pixels:
        pixel_id = pixel.get("id")
        pixel_name = pixel.get("name", "Unknown")
        if not pixel_id:
            continue
            
        # Fetch event stats for this pixel
        logger.info(f"🎯 [DEBUG] Fetching event stats for pixel {pixel_id}")
        event_stats = await meta_service.get_pixel_event_stats(pixel_id, access_token)
        
        # Analyze the pixel
        analysis = _analyze_pixel_health(pixel, event_stats)
        analyzed_pixels.append(analysis)
        
        if audit_logger:
            health = analysis.get("health_score", 0)
            status = "✅ Healthy" if analysis.get("is_healthy") else "⚠️ Issues"
            audit_logger.log_processing_step(f"Pixel '{pixel_name[:20]}': Score {health} ({status})")
    
    # Determine primary pixel (the healthiest or most active one)
    primary_pixel = None
    if analyzed_pixels:
        # Sort by health score descending
        sorted_pixels = sorted(analyzed_pixels, key=lambda x: x["health_score"], reverse=True)
        primary_pixel = sorted_pixels[0]
    
    # Aggregate issues and recommendations
    all_issues = []
    all_recommendations = []
    for p in analyzed_pixels:
        all_issues.extend(p.get("issues", []))
        all_recommendations.extend(p.get("recommendations", []))
    
    # Remove duplicates while preserving order
    all_issues = list(dict.fromkeys(all_issues))
    all_recommendations = list(dict.fromkeys(all_recommendations))
    
    pixel_data = {
        "total_pixels": len(analyzed_pixels),
        "pixels": analyzed_pixels,
        "primary_pixel": primary_pixel,
        "issues": all_issues,
        "recommendations": all_recommendations
    }
    
    # --- AUDIT LOGGING: Complete ---
    if audit_logger:
        audit_logger.log_node_complete(
            node_name="fetch_pixel_data",
            output_data={
                "total_pixels": len(analyzed_pixels),
                "primary_pixel_health": primary_pixel.get("health_score") if primary_pixel else "N/A",
                "total_issues": len(all_issues),
                "total_recommendations": len(all_recommendations)
            },
            success=True
        )
    
    logger.info(f"🎯 [DEBUG] Pixel Audit Complete. Health Score: {primary_pixel['health_score'] if primary_pixel else 'N/A'}")
    await status_logger.complete_step(f"Analyzed {len(analyzed_pixels)} pixel(s)")
    
    return {"pixel_data": pixel_data}
