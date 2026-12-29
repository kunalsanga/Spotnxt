# agents/tools/analysis/objective_recommendations.py
from agents.state import AgentState
from typing import Dict, List

def extract_issue_key(issue_str: str) -> str:
    """Extract issue key from issue string."""
    issue_lower = issue_str.lower()
    
    if "high cpm" in issue_lower or "cpm" in issue_lower:
        return "high_cpm"
    elif "low ctr" in issue_lower or "ctr" in issue_lower:
        return "low_ctr"
    elif "high cpc" in issue_lower or "cpc" in issue_lower:
        return "high_cpc"
    elif "low roas" in issue_lower or "roas" in issue_lower:
        return "low_roas"
    elif "high cpa" in issue_lower or "cpa" in issue_lower:
        return "high_cpa"
    elif "low reach" in issue_lower or "reach" in issue_lower:
        return "low_reach"
    elif "high frequency" in issue_lower or "frequency" in issue_lower:
        return "high_frequency"
    elif "low clicks" in issue_lower or "clicks" in issue_lower:
        return "low_clicks"
    elif "low conversion" in issue_lower or "conversion" in issue_lower:
        return "low_conversion_rate"
    elif "high cpl" in issue_lower or "cpl" in issue_lower:
        return "high_cpl"
    elif "low lead quality" in issue_lower:
        return "low_lead_quality"
    elif "low form completion" in issue_lower:
        return "low_form_completion"
    else:
        return "general_issue"

async def generate_objective_specific_recommendations(state: AgentState):
    """
    Generate recommendations tailored to campaign objective
    """
    campaigns = state.get("meta_ads_data", [])
    objective_data = state.get("objective_analysis", [])
    issues = state.get("objective_aware_issues", [])
    
    recommendations = []
    
    OBJECTIVE_RECOMMENDATIONS = {
        "BRAND_AWARENESS": {
            "high_cpm": "Switch to broader targeting or cheaper placements",
            "low_reach": "Increase budget or expand audience demographics",
            "high_frequency": "Implement frequency capping or expand audience"
        },
        "TRAFFIC": {
            "low_ctr": "Test new ad creatives with stronger CTAs",
            "high_cpc": "Refine keywords or switch to cost cap bidding",
            "low_clicks": "Increase ad relevance score or budget"
        },
        "CONVERSIONS": {
            "low_roas": "Focus on retargeting or higher-value audiences",
            "high_cpa": "Optimize landing pages or improve ad-to-page consistency",
            "low_conversion_rate": "Simplify checkout process or add trust signals"
        },
        "LEAD_GENERATION": {
            "high_cpl": "Qualify leads better or test lead form optimization",
            "low_lead_quality": "Add qualifying questions or improve targeting",
            "low_form_completion": "Shorten form fields or add progress indicator"
        }
    }
    
    for issue in issues:
        objective_type = issue.get("objective_context", "UNKNOWN")
        if isinstance(objective_type, str) and " " in objective_type:
            objective_type = objective_type.split()[0]
        
        issue_key = extract_issue_key(issue.get("issue", ""))
        
        # Get objective-specific fix
        fix_template = OBJECTIVE_RECOMMENDATIONS.get(objective_type, {}).get(issue_key)
        
        if fix_template:
            recommendations.append({
                "campaign": issue.get("campaign", "Unknown"),
                "issue": issue.get("issue", "Unknown issue"),
                "recommendation": fix_template,
                "objective_aligned": True,
                "priority": "HIGH" if objective_type == "CONVERSIONS" else "MEDIUM"
            })
        else:
            # Fallback recommendation
            recommendations.append({
                "campaign": issue.get("campaign", "Unknown"),
                "issue": issue.get("issue", "Unknown issue"),
                "recommendation": f"Review {objective_type} campaign settings and adjust based on performance",
                "objective_aligned": True,
                "priority": "MEDIUM"
            })
    
    return {"objective_specific_recommendations": recommendations}