# agents/subgraphs/competitor.py
"""
Competitor Analysis Specialist

This specialist node runs competitor intelligence analysis:
1. Extracts user's ad context from state
2. Runs competitor comparison via the existing module
3. Returns optimization recommendations
"""

import logging
from typing import Dict, Any
from agents.state import AgentState

# Import the existing competitor analysis module
from agents.tools.analysis.competitor_analysis import run_competitor_analysis

logger = logging.getLogger(__name__)


async def competitor_specialist_node(state: AgentState) -> Dict[str, Any]:
    """
    Competitor analysis specialist node.
    
    Compares user's ads against competitor winning patterns
    and generates optimization recommendations.
    """
    logger.info("🔍 Competitor Specialist: Starting competitor analysis...")
    
    try:
        # 1. Extract user's ad context from state
        # meta_ads_data is a List[Dict], not a dict with 'campaigns' key
        meta_ads_data = state.get("meta_ads_data", [])
        logger.info(f"   📊 meta_ads_data type: {type(meta_ads_data)}, length: {len(meta_ads_data) if isinstance(meta_ads_data, list) else 'N/A'}")
        
        # Handle both list and dict formats for flexibility
        if isinstance(meta_ads_data, dict):
            campaigns = meta_ads_data.get("campaigns", [])
        elif isinstance(meta_ads_data, list):
            campaigns = meta_ads_data  # It's already the list of campaigns
        else:
            campaigns = []
        
        logger.info(f"   📊 Campaigns found: {len(campaigns)}")
        
        # Get first campaign's objective for industry detection
        campaign_objective = ""
        current_ad_concept = ""
        
        if campaigns and len(campaigns) > 0:
            first_campaign = campaigns[0] if isinstance(campaigns[0], dict) else {}
            campaign_objective = first_campaign.get("objective", "CONVERSIONS")
            campaign_name = first_campaign.get("name", "")
            
            logger.info(f"   📊 First campaign: name='{campaign_name}', objective='{campaign_objective}'")
            
            # Try to get ad creative text
            ad_sets = first_campaign.get("ad_sets", [])
            if ad_sets and len(ad_sets) > 0:
                first_ad_set = ad_sets[0] if isinstance(ad_sets[0], dict) else {}
                ads = first_ad_set.get("ads", [])
                if ads and len(ads) > 0:
                    ad = ads[0] if isinstance(ads[0], dict) else {}
                    # Get creative body text if available
                    creative = ad.get("creative", {}) if isinstance(ad.get("creative"), dict) else {}
                    creative_body = creative.get("body", "")
                    creative_title = creative.get("title", "")
                    current_ad_concept = f"{creative_title}\n{creative_body}".strip()
            
            # Fallback to campaign name if no creative text
            if not current_ad_concept:
                current_ad_concept = campaign_name
        
        # Determine search term based on campaign data
        # This is a simple heuristic - can be improved
        search_term = _detect_industry(campaign_objective, current_ad_concept)
        
        logger.info(f"   📊 Detected industry/search: '{search_term}'")
        logger.info(f"   📝 Ad concept: '{current_ad_concept[:100]}'")
        
        # 2. Run competitor analysis
        logger.info(f"   🚀 Running competitor analysis pipeline...")
        recommendations = await run_competitor_analysis(
            search_term=search_term,
            current_ad_concept=current_ad_concept or "General marketing ad"
        )
        
        logger.info(f"   ✅ Competitor analysis complete! Recommendations length: {len(recommendations) if recommendations else 0}")
        logger.info(f"   📝 Recommendations preview: {str(recommendations)[:200]}...")
        
        # 3. Return updated state
        return {
            "competitor_recommendations": recommendations,
            "competitor_search_term": search_term,
        }
        
    except Exception as e:
        logger.error(f"   ❌ Competitor analysis failed: {e}", exc_info=True)
        return {
            "competitor_recommendations": f"Competitor analysis encountered an error: {str(e)}. Please ensure META_ACCESS_TOKEN and COMPETITOR_DB_URL are configured.",
            "competitor_error": str(e),
        }


def _detect_industry(objective: str, ad_text: str) -> str:
    """
    Simple heuristic to detect industry from campaign data.
    
    This can be enhanced with LLM-based detection in the future.
    """
    ad_text_lower = ad_text.lower()
    objective_lower = objective.lower()
    
    # Finance/Fintech keywords
    if any(kw in ad_text_lower for kw in ["loan", "credit", "pay", "finance", "bank", "money", "salary", "emi"]):
        return "fintech"
    
    # E-commerce keywords  
    if any(kw in ad_text_lower for kw in ["shop", "buy", "sale", "discount", "offer", "product"]):
        return "ecommerce"
    
    # SaaS keywords
    if any(kw in ad_text_lower for kw in ["software", "app", "platform", "tool", "subscription", "trial"]):
        return "saas"
    
    # Real Estate keywords
    if any(kw in ad_text_lower for kw in ["property", "home", "apartment", "real estate", "flat", "house"]):
        return "real estate"
    
    # Education keywords
    if any(kw in ad_text_lower for kw in ["course", "learn", "education", "training", "certificate"]):
        return "education"
    
    # Default based on objective
    if "lead" in objective_lower:
        return "lead generation"
    if "conversion" in objective_lower:
        return "ecommerce"
    
    return "general marketing"
