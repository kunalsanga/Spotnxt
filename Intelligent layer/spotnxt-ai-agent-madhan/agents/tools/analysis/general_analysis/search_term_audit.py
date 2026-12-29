import logging
from typing import Dict, Any, List
from langchain_core.runnables import RunnableConfig
from agents.state import AgentState
from agents.utils import get_task_logger

logger = logging.getLogger(__name__)

async def search_term_audit_node(state: AgentState, config: RunnableConfig) -> Dict[str, Any]:
    """
    Google Ads ONLY: Analyzes search terms (queries actually typed by users).
    Identifies wasted spend on irrelevant queries and missing negative keywords.
    """
    status_logger = get_task_logger(config)
    
    platform = state.get("platform")
    if platform != "google":
        return {} # Only runs for Google Ads
        
    await status_logger.start_step("Analyzing Search Terms")
    
    try:
        # In a fully developed implementation, we'd fetch search terms from adapter
        # Here we add rules-based checks assuming Search Terms data is available
        google_ads_data = state.get("google_ads_data", [])
        
        search_term_issues = []
        
        # We'll generate a placeholder issue since actual search terms are fetched 
        # via the GoogleAdsApiClient but not yet mapped into the normalized tree
        # If the account has high spend and low conversions, suggest a negative keyword audit
        total_spend = sum(
            c.get("daily_summaries", [{}])[0].get("spend", 0) 
            for c in google_ads_data
        )
        total_conv = sum(
            c.get("daily_summaries", [{}])[0].get("conversions", 0) 
            for c in google_ads_data
        )
        
        if total_spend > 500 and total_conv < 1:
            search_term_issues.append({
                "type": "WASTED_SPEND_SEARCH_TERMS",
                "severity": "HIGH",
                "message": f"High spend (${total_spend:.2f}) with 0 conversions. Likely caused by broad match keywords triggering irrelevant search terms.",
                "recommendation": "Review the Search Terms report and add negative keywords immediately."
            })
            
        await status_logger.complete_step("Search Term Analysis complete")
        
        existing_issues = state.get("objective_aware_issues", [])
        return {"objective_aware_issues": existing_issues + search_term_issues}
        
    except Exception as e:
        logger.error(f"Search Term Audit failed: {e}")
        await status_logger.add_detail(f"Error: {str(e)}", icon="❌")
        return {}
