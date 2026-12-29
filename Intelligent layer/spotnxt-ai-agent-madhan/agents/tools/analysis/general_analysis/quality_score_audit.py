import logging
from typing import Dict, Any, List
from langchain_core.runnables import RunnableConfig
from agents.state import AgentState
from agents.utils import get_task_logger

logger = logging.getLogger(__name__)

async def quality_score_audit_node(state: AgentState, config: RunnableConfig) -> Dict[str, Any]:
    """
    Google Ads ONLY: Analyzes keyword Quality Scores and provides recommendations.
    Quality Score (1-10) is composed of: Expected CTR, Ad Relevance, and Landing Page Experience.
    """
    status_logger = get_task_logger(config)
    
    platform = state.get("platform")
    if platform != "google":
        return {} # Only runs for Google Ads
        
    await status_logger.start_step("Analyzing Quality Scores")
    
    # Normally we would fetch this using adapter.fetch_quality_scores() 
    # but we'll mock the analysis logic based on standard Google QS rules
    from services.platforms.factory import get_platform_adapter
    adapter = get_platform_adapter("google")
    
    ad_account_id = str(state.get("ad_account_id", ""))
    access_token = state.get("access_token")
    
    try:
        # In a real implementation, we'd add fetch_quality_scores to the adapter
        # For now we'll do a basic check on the insights data we already have
        google_ads_data = state.get("google_ads_data", [])
        
        low_qs_keywords = []
        avg_qs = 0.0
        qs_count = 0
        
        # Analyze QS from campaigns if available
        for campaign in google_ads_data:
            for adset in campaign.get("ad_sets", []):
                for insight in adset.get("daily_summaries", []):
                    qs = insight.get("quality_score")
                    if qs is not None:
                        avg_qs += qs
                        qs_count += 1
                        if qs < 5:
                            low_qs_keywords.append({
                                "campaign": campaign.get("name"),
                                "ad_group": adset.get("name"),
                                "score": qs
                            })
                            
        if qs_count > 0:
            avg_qs /= qs_count
            
        qs_issues = []
        if avg_qs > 0 and avg_qs < 6:
            qs_issues.append({
                "type": "POOR_QUALITY_SCORE",
                "severity": "HIGH",
                "message": f"Account average Quality Score is low ({avg_qs:.1f}/10). This increases CPC.",
                "recommendation": "Improve ad relevance and landing page experience for top spend keywords."
            })
            
        if low_qs_keywords:
            qs_issues.append({
                "type": "LOW_QS_KEYWORDS",
                "severity": "MEDIUM",
                "message": f"Found {len(low_qs_keywords)} keywords with Quality Score below 5.",
                "recommendation": "Pause these keywords or group them into tighter ad groups with more relevant ad copy."
            })
            
        await status_logger.complete_step(f"Quality Score Analysis complete")
        
        # We append these to objective_aware_issues so they appear in the final report
        existing_issues = state.get("objective_aware_issues", [])
        return {"objective_aware_issues": existing_issues + qs_issues}
        
    except Exception as e:
        logger.error(f"Quality Score Audit failed: {e}")
        await status_logger.add_detail(f"Error: {str(e)}", icon="❌")
        return {}
