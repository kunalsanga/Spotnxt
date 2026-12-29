# agents/tools/analysis/sentiment_analysis/sentiment_audit.py
"""
Main Sentiment Analysis Audit Node for Spotnxt.

This node integrates with the audit workflow to:
1. Fetch comments for all ads in the account
2. Process through GPT-4 for sentiment analysis
3. Calculate DeepScores with viral dampening
4. Classify into 7 business emotions
5. Generate actionable insights

Follows the same pattern as pixel_audit.py for consistency.
"""

import logging
import asyncio
from typing import Dict, Any, List
from langchain_core.runnables import RunnableConfig
from agents.state import AgentState
from agents.utils import get_task_logger
from db.session import AsyncSessionLocal

from services.meta.sentiment_api import sentiment_api
from agents.tools.analysis.sentiment_analysis.comment_processor import analyze_comments
from agents.tools.analysis.sentiment_analysis.deep_score_calculator import calculate_all_metrics
from agents.tools.analysis.sentiment_analysis.emotion_classifier import (
    classify_emotions_batch,
    aggregate_emotion_breakdown,
    get_urgent_actions,
    generate_recommendations
)

logger = logging.getLogger(__name__)

# Maximum comments to analyze per ad (for cost control)
MAX_COMMENTS_PER_AD = 200

# Maximum total comments (to prevent very long processing times)
MAX_TOTAL_COMMENTS = 1000


async def sentiment_audit_node(state: AgentState, config: RunnableConfig) -> Dict[str, Any]:
    """
    Main sentiment analysis node for the audit workflow.
    
    This node:
    1. Gets all ads with their post IDs
    2. Fetches comments for each post (in parallel)
    3. Filters spam and processes through GPT-4
    4. Calculates DeepScores and emotion classifications
    5. Returns structured sentiment data
    """
    # --- AUDIT FLOW LOGGING ---
    from utils.audit_logger import get_audit_logger
    audit_logger = get_audit_logger()
    
    status_logger = get_task_logger(config)
    await status_logger.start_step("Analyzing Comment Sentiment")
    
    logger.info("--- 💬 [DEBUG] Starting Sentiment Analysis Audit ---")
    
    ad_account_id = state.get("ad_account_id", "")
    
    if audit_logger:
        audit_logger.log_node_start(
            node_name="fetch_sentiment",
            file_name="sentiment_audit.py",
            input_data={"ad_account_id": ad_account_id}
        )
    
    # Validate input
    if not ad_account_id:
        if audit_logger:
            audit_logger.log_decision("Validation", "SKIP - No ad account ID")
            audit_logger.log_node_complete(node_name="fetch_sentiment", success=True)
        logger.warning("💬 [DEBUG] No ad_account_id in state, skipping sentiment audit")
        await status_logger.complete_step("Skipped - No ad account")
        return {"sentiment_data": _empty_sentiment_data("No ad account ID provided")}
    
    # Get access token from database
    if audit_logger:
        audit_logger.log_processing_step("Fetching credentials from database...")
    
    try:
        async with AsyncSessionLocal() as db:
            from sqlalchemy import select
            from models.meta.ad_accounts import MetaAdAccount
            
            result = await db.execute(
                select(MetaAdAccount).where(MetaAdAccount.fb_account_id == ad_account_id)
            )
            account = result.scalar_one_or_none()
            
            if not account:
                if audit_logger:
                    audit_logger.log_decision("Database Lookup", "SKIP - Account not found")
                    audit_logger.log_node_complete(node_name="fetch_sentiment", success=True)
                logger.warning(f"💬 [DEBUG] No ad account found with ID {ad_account_id}")
                await status_logger.complete_step("Skipped - Account not found")
                return {"sentiment_data": _empty_sentiment_data("Ad account not found")}
            
            if not account.access_token:
                if audit_logger:
                    audit_logger.log_decision("Credentials", "SKIP - No access token")
                    audit_logger.log_node_complete(node_name="fetch_sentiment", success=True)
                logger.warning(f"💬 [DEBUG] No access token for account {ad_account_id}")
                await status_logger.complete_step("Skipped - No access token")
                return {"sentiment_data": _empty_sentiment_data("No access token available")}
            
            access_token = account.access_token
            fb_account_id = account.fb_account_id.replace("act_", "") if account.fb_account_id else ""
            
            if audit_logger:
                audit_logger.log_processing_step(f"Credentials found for FB Account: {fb_account_id[:6]}...")
                
    except Exception as e:
        if audit_logger:
            audit_logger.log_error("fetch_sentiment", str(e))
            audit_logger.log_node_complete(node_name="fetch_sentiment", success=False)
        logger.error(f"💬 [DEBUG] Database error: {e}")
        await status_logger.complete_step("Failed - Database error")
        return {"sentiment_data": _empty_sentiment_data(str(e))}
    
    # Step 1: Get ads with post IDs
    if audit_logger:
        audit_logger.log_processing_step("Fetching ads with post IDs...")
    
    logger.info(f"💬 [SENTIMENT DEBUG] Starting ad fetch for account: {fb_account_id}")
    
    try:
        ads_with_posts = await sentiment_api.get_ads_with_post_ids(
            fb_account_id, access_token
        )
    except Exception as e:
        logger.error(f"💬 [DEBUG] Failed to fetch ads: {e}")
        if audit_logger:
            audit_logger.log_error("fetch_sentiment", f"Failed to fetch ads: {e}")
        ads_with_posts = []
    
    if not ads_with_posts:
        if audit_logger:
            audit_logger.log_decision("Ads Found", "NONE - No ads with accessible posts")
            audit_logger.log_node_complete(node_name="fetch_sentiment", success=True)
        logger.info("💬 [DEBUG] No ads with post IDs found")
        await status_logger.complete_step("No ads with comments found")
        return {"sentiment_data": _empty_sentiment_data("No ads with accessible posts found")}
    
    if audit_logger:
        audit_logger.log_processing_step(f"Found {len(ads_with_posts)} ads with post IDs")
    
    logger.info(f"💬 [DEBUG] Found {len(ads_with_posts)} ads with post IDs")
    
    # Step 1.5: Get Page Access Token (needed for reading comments)
    # Comments on page posts require page-level access, not just user access
    page_access_token = access_token  # Default to user token
    try:
        pages = await sentiment_api.get_page_access_token(access_token)
        if pages:
            # Extract page ID from post IDs (format: PAGE_ID_POST_ID)
            first_post_id = ads_with_posts[0]["post_id"]
            page_id = first_post_id.split("_")[0] if "_" in first_post_id else None
            
            if page_id and page_id in pages:
                page_access_token = pages[page_id]["access_token"]
                logger.info(f"💬 [DEBUG] Using Page Access Token for page: {pages[page_id]['name']}")
            else:
                logger.warning(f"💬 [DEBUG] No page token found for page ID: {page_id}, using user token")
        else:
            logger.warning("💬 [DEBUG] No pages returned, using user token for comments")
    except Exception as e:
        logger.warning(f"💬 [DEBUG] Failed to get page token, using user token: {e}")
    
    # Step 2: Fetch comments for each post (in parallel with rate limiting)
    post_ids = [ad["post_id"] for ad in ads_with_posts]
    
    if audit_logger:
        audit_logger.log_processing_step(f"Fetching comments for {len(post_ids)} posts...")
    
    logger.info(f"💬 [SENTIMENT DEBUG] Post IDs to fetch comments for: {post_ids}")
    
    try:
        comments_map, has_perm_error = await sentiment_api.get_comments_for_multiple_posts(
            post_ids=post_ids,
            access_token=page_access_token,  # Use page token!
            comments_per_post=MAX_COMMENTS_PER_AD
        )
    except Exception as e:
        logger.error(f"💬 [DEBUG] Failed to fetch comments: {e}")
        if audit_logger:
            audit_logger.log_error("fetch_sentiment", f"Failed to fetch comments: {e}")
        comments_map = {}
        has_perm_error = False

    if has_perm_error and not any(comments_map.values()):
        logger.info("💬 [DEBUG] Permission error detected with no comments returned. Triggering reauth alert.")
        await status_logger.complete_step("Missing permissions to read comments")
        return {"sentiment_data": _empty_sentiment_data("Missing Permissions. Click 'Grant Access' to fix this.", is_permission_error=True)}
    
    # Combine all comments (limit total)
    all_comments = []
    for post_id, comments in comments_map.items():
        if comments:
            logger.info(f"💬 [SENTIMENT DEBUG] Post {post_id}: {len(comments)} comments")
        all_comments.extend(comments)
        if len(all_comments) >= MAX_TOTAL_COMMENTS:
            break
    
    all_comments = all_comments[:MAX_TOTAL_COMMENTS]
    
    if not all_comments:
        if audit_logger:
            audit_logger.log_decision("Comments Found", "NONE - No comments on ads")
            audit_logger.log_node_complete(node_name="fetch_sentiment", success=True)
        logger.info("💬 [DEBUG] No comments found on any ads")
        await status_logger.complete_step("No comments to analyze")
        return {"sentiment_data": _empty_sentiment_data("No comments found on ads")}
    
    if audit_logger:
        audit_logger.log_processing_step(f"Fetched {len(all_comments)} total comments")
    
    logger.info(f"💬 [DEBUG] Total comments to analyze: {len(all_comments)}")
    
    # Step 3: Process through GPT-4 for sentiment analysis
    if audit_logger:
        audit_logger.log_processing_step("Running GPT-4 sentiment analysis...")
    
    await status_logger.start_step(f"Analyzing {len(all_comments)} comments with AI")
    
    try:
        analysis_result = await analyze_comments(all_comments, batch_size=50)
        analyzed_comments = analysis_result.get("analyzed_comments", [])
        spam_filtered = analysis_result.get("spam_filtered", 0)
    except Exception as e:
        logger.error(f"💬 [DEBUG] GPT-4 analysis failed: {e}")
        if audit_logger:
            audit_logger.log_error("fetch_sentiment", f"GPT-4 analysis failed: {e}")
        analyzed_comments = []
        spam_filtered = 0
    
    if not analyzed_comments:
        if audit_logger:
            audit_logger.log_node_complete(node_name="fetch_sentiment", success=True)
        await status_logger.complete_step("No valid comments to analyze")
        return {"sentiment_data": _empty_sentiment_data("All comments were spam or analysis failed")}
    
    if audit_logger:
        audit_logger.log_processing_step(f"GPT-4 analyzed {len(analyzed_comments)} comments, filtered {spam_filtered} spam")
    
    # Step 4: Calculate DeepScores
    if audit_logger:
        audit_logger.log_processing_step("Calculating DeepScores...")
    
    metrics = calculate_all_metrics(analyzed_comments)
    
    # Step 5: Classify emotions
    if audit_logger:
        audit_logger.log_processing_step("Classifying business emotions...")
    
    comments_with_emotions = classify_emotions_batch(metrics.get("analyzed_comments", []))
    emotion_breakdown = aggregate_emotion_breakdown(comments_with_emotions)
    urgent_actions = get_urgent_actions(comments_with_emotions)
    recommendations = generate_recommendations(emotion_breakdown)
    
    # Step 6: Build final sentiment data structure
    sentiment_data = {
        # Summary metrics
        "ad_health_score": metrics.get("ad_health_score", 100),
        "controversy_index": metrics.get("controversy_index", 0.0),
        "time_weighted_sentiment": metrics.get("time_weighted_sentiment", 0.0),
        "sentiment_trend": metrics.get("sentiment_trend", {}),
        
        # Emotion analysis
        "emotion_breakdown": emotion_breakdown,
        "dominant_emotion": emotion_breakdown.get("dominant_emotion", "neutral"),
        "dominant_zone": emotion_breakdown.get("dominant_zone", "neutral"),
        
        # Category analysis (aspect-based)
        "category_breakdown": metrics.get("category_breakdown", {}),
        
        # Actionable insights
        "urgent_actions": urgent_actions,
        "recommendations": recommendations,
        "top_issues": metrics.get("top_issues", []),
        "top_positive": metrics.get("top_positive", []),
        
        # Stats
        "stats": {
            "total_comments_fetched": len(all_comments),
            "spam_filtered": spam_filtered,
            "comments_analyzed": len(analyzed_comments),
            "ads_analyzed": len(ads_with_posts),
            "posts_with_comments": sum(1 for c in comments_map.values() if c)
        },
        
        # Alert for UI
        "alert": _generate_alert(emotion_breakdown, metrics.get("ad_health_score", 100))
    }
    
    # --- AUDIT LOGGING: Complete ---
    if audit_logger:
        audit_logger.log_node_complete(
            node_name="fetch_sentiment",
            output_data={
                "health_score": sentiment_data["ad_health_score"],
                "controversy_index": sentiment_data["controversy_index"],
                "dominant_emotion": sentiment_data["dominant_emotion"],
                "comments_analyzed": sentiment_data["stats"]["comments_analyzed"],
                "urgent_actions_count": len(urgent_actions)
            },
            success=True
        )
    
    logger.info(f"💬 [DEBUG] Sentiment Analysis Complete. Health: {sentiment_data['ad_health_score']}, Dominant: {sentiment_data['dominant_emotion']}")
    await status_logger.complete_step(f"Analyzed {len(analyzed_comments)} comments")
    
    return {"sentiment_data": sentiment_data}


def _empty_sentiment_data(message: str, is_permission_error: bool = False) -> Dict[str, Any]:
    """Return empty sentiment data structure with a message."""
    
    alert = {
        "severity": "warning" if is_permission_error else "info",
        "title": "Missing Permission: Read Comments" if is_permission_error else "No Sentiment Data",
        "description": "Meta requires your explicit permission to analyze comments." if is_permission_error else message,
    }
    
    if is_permission_error:
        alert["action"] = {
            "label": "Grant Access",
            "url": "/api/meta/auth/reauthorize"
        }
        
    return {
        "ad_health_score": 100,
        "controversy_index": 0.0,
        "time_weighted_sentiment": 0.0,
        "sentiment_trend": {"direction": "stable", "change": 0.0},
        "emotion_breakdown": {},
        "dominant_emotion": "neutral",
        "dominant_zone": "neutral",
        "category_breakdown": {},
        "urgent_actions": [],
        "recommendations": [],
        "top_issues": [],
        "top_positive": [],
        "stats": {
            "total_comments_fetched": 0,
            "spam_filtered": 0,
            "comments_analyzed": 0,
            "ads_analyzed": 0,
            "posts_with_comments": 0
        },
        "alert": alert,
        "message": message
    }


def _generate_alert(emotion_breakdown: Dict[str, Any], health_score: int) -> Dict[str, Any]:
    """Generate an alert based on sentiment analysis results."""
    zone_counts = emotion_breakdown.get("zone_counts", {})
    red_count = zone_counts.get("red", 0)
    yellow_count = zone_counts.get("yellow", 0)
    green_count = zone_counts.get("green", 0)
    
    if red_count > 5 or health_score < 40:
        return {
            "severity": "critical",
            "title": "🚨 Critical Sentiment Issues",
            "description": f"{red_count} critical issues detected. Immediate action required.",
            "icon": "🚨"
        }
    elif red_count > 0 or health_score < 60:
        return {
            "severity": "warning",
            "title": "⚠️ Sentiment Concerns Detected",
            "description": f"{red_count} issues need attention. Review recommended.",
            "icon": "⚠️"
        }
    elif yellow_count > green_count:
        return {
            "severity": "info",
            "title": "💬 Engagement Opportunities",
            "description": f"{yellow_count} questions/concerns awaiting response.",
            "icon": "💬"
        }
    elif green_count > 0:
        return {
            "severity": "success",
            "title": "✅ Positive Sentiment",
            "description": f"{green_count} positive comments. Consider pinning best ones.",
            "icon": "✅"
        }
    else:
        return {
            "severity": "info",
            "title": "➖ Neutral Sentiment",
            "description": "No significant sentiment signals detected.",
            "icon": "➖"
        }
