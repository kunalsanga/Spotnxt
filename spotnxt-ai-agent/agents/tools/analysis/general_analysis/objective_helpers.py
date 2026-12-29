# agents/tools/analysis/objective_helpers.py
import logging
from typing import Dict, Any, List

logger = logging.getLogger(__name__)

# Enhanced Objective classification mapping with more Meta objectives
OBJECTIVE_CLASSIFICATION = {
    # Awareness Objectives
    "BRAND_AWARENESS": {"type": "AWARENESS", "primary_kpi": "CPM", "target_kpis": ["cpm", "reach", "frequency"]},
    "REACH": {"type": "AWARENESS", "primary_kpi": "REACH", "target_kpis": ["reach", "cpm", "frequency"]},
    "OUTCOME_AWARENESS": {"type": "AWARENESS", "primary_kpi": "CPM", "target_kpis": ["cpm", "reach", "frequency"]},
    "AWARENESS": {"type": "AWARENESS", "primary_kpi": "CPM", "target_kpis": ["cpm", "reach", "frequency"]},
    
    # Consideration Objectives
    "TRAFFIC": {"type": "CONSIDERATION", "primary_kpi": "CTR", "target_kpis": ["ctr", "cpc", "clicks"]},
    "ENGAGEMENT": {"type": "CONSIDERATION", "primary_kpi": "CPE", "target_kpis": ["cpe", "engagement_rate"]},
    "APP_INSTALLS": {"type": "CONSIDERATION", "primary_kpi": "CPI", "target_kpis": ["cpi", "installs"]},
    "VIDEO_VIEWS": {"type": "CONSIDERATION", "primary_kpi": "CPV", "target_kpis": ["cpv", "video_views"]},
    "LEAD_GENERATION": {"type": "CONSIDERATION", "primary_kpi": "CPL", "target_kpis": ["cpl", "leads"]},
    "CONSIDERATION": {"type": "CONSIDERATION", "primary_kpi": "CTR", "target_kpis": ["ctr", "cpc", "engagement"]},
    
    # Conversion Objectives
    "CONVERSIONS": {"type": "CONVERSION", "primary_kpi": "ROAS", "target_kpis": ["roas", "cpa", "conversions"]},
    "CATALOG_SALES": {"type": "CONVERSION", "primary_kpi": "ROAS", "target_kpis": ["roas", "cpa", "purchases"]},
    "STORE_TRAFFIC": {"type": "CONVERSION", "primary_kpi": "CPV", "target_kpis": ["cpv", "store_visits"]},
    "PURCHASE": {"type": "CONVERSION", "primary_kpi": "ROAS", "target_kpis": ["roas", "cpa", "purchases"]},
    "SALES": {"type": "CONVERSION", "primary_kpi": "ROAS", "target_kpis": ["roas", "cpa", "sales"]},
    "CONVERSION": {"type": "CONVERSION", "primary_kpi": "ROAS", "target_kpis": ["roas", "cpa", "conversions"]},
}

# Enhanced Objective-specific thresholds
OBJECTIVE_THRESHOLDS = {
    "AWARENESS": {
        "ctr": 0.3,    # Lower expectation for awareness
        "cpm": 15.0,   # Max CPM for awareness campaigns
        "frequency": 5.0,  # Max frequency before fatigue
        "reach": 10000,  # Minimum reach expectation
    },
    "CONSIDERATION": {
        "ctr": 1.5,    # Medium expectation
        "cpc": 1.0,    # Max CPC
        "cpl": 30.0,   # Max CPL for lead gen
        "clicks": 100,  # Minimum clicks expectation
    },
    "CONVERSION": {
        "ctr": 1.0,    # Lower CTR okay if ROAS is good
        "roas": 2.0,   # Min ROAS
        "cpa": 40.0,   # Max CPA
        "conversion_rate": 2.0,  # Minimum conversion rate
    }
}

def classify_objective(raw_objective: str) -> Dict[str, Any]:
    """Classify Meta objective into standard categories"""
    raw_obj_upper = raw_objective.upper()
    
    for meta_obj, classification in OBJECTIVE_CLASSIFICATION.items():
        if meta_obj in raw_obj_upper:
            return classification
    
    # Try partial matching
    if "AWARE" in raw_obj_upper:
        return OBJECTIVE_CLASSIFICATION["AWARENESS"]
    elif "TRAFFIC" in raw_obj_upper or "CLICK" in raw_obj_upper:
        return OBJECTIVE_CLASSIFICATION["TRAFFIC"]
    elif "CONVERSION" in raw_obj_upper or "PURCHASE" in raw_obj_upper or "SALES" in raw_obj_upper:
        return OBJECTIVE_CLASSIFICATION["CONVERSIONS"]
    elif "LEAD" in raw_obj_upper:
        return OBJECTIVE_CLASSIFICATION["LEAD_GENERATION"]
    
    # Default fallback
    logger.warning(f"Could not classify objective: {raw_objective}")
    return {"type": "UNKNOWN", "primary_kpi": "SPEND", "target_kpis": ["spend", "impressions"]}

def get_objective_threshold(metric: str, objective_type: str, default_threshold: float) -> float:
    """Get objective-specific threshold for a metric"""
    thresholds = OBJECTIVE_THRESHOLDS.get(objective_type, {})
    return thresholds.get(metric.lower(), default_threshold)

def categorize_rules_by_objective(rules: List[Any]) -> Dict[str, List[Any]]:
    """Organize rules by which objectives they're relevant for"""
    objective_rules = {
        "AWARENESS": [],
        "CONSIDERATION": [],
        "CONVERSION": [],
        "ALL": []
    }
    
    for rule in rules:
        # Rule metadata should indicate objective relevance
        if hasattr(rule, 'objective_relevance'):
            for obj_type in rule.objective_relevance:
                if obj_type in objective_rules:
                    objective_rules[obj_type].append(rule)
        else:
            # Default: apply to all
            objective_rules["ALL"].append(rule)
    
    return objective_rules

def get_objective_specific_fix(issue: str, objective_type: str) -> str:
    """Get objective-specific fix recommendations"""
    FIX_TEMPLATES = {
        "AWARENESS": {
            "Weak Creative Hook": "For awareness: Focus on visual storytelling, brand imagery, and emotional connection. Use bold visuals with minimal text.",
            "Low CTR": "Test different visual hooks and opening sequences. Focus on stopping the scroll rather than immediate clicks.",
            "High CPM": "Switch to broader targeting or cheaper placements like Facebook Feed",
            "Low Reach": "Increase daily budget by 20-30% or expand audience demographics"
        },
        "CONVERSION": {
            "Weak Creative Hook": "For conversions: Highlight specific benefits, include clear CTAs, and show social proof/testimonials.",
            "Low ROAS": "Focus budget on retargeting audiences and high-LTV customers",
            "High CPA": "Optimize landing page load speed and add trust signals",
            "Low CTR": "Test urgency-based copy (Limited Time Offer) and stronger value propositions"
        },
        "CONSIDERATION": {
            "Weak Creative Hook": "For consideration: Use problem-solution framing, educational content, and clear next steps.",
            "Low CTR": "Test curiosity-driven headlines and clearer value propositions",
            "High CPC": "Refine targeting to more specific, high-intent audiences"
        },
        "UNKNOWN": {
            "Weak Creative Hook": "Improve creative messaging and visuals to increase engagement",
            "Low CTR": "Test different ad variations with stronger hooks and clearer CTAs"
        }
    }
    
    # Get the base objective type (remove "BRAND_" prefix if present)
    base_obj_type = objective_type.replace("BRAND_", "")
    
    obj_fixes = FIX_TEMPLATES.get(base_obj_type, FIX_TEMPLATES["UNKNOWN"])
    return obj_fixes.get(issue, f"Address {issue} based on {objective_type} campaign goals")
# Add helper functions that were missing
def calculate_campaign_metrics(campaign: dict) -> dict:
    """Calculate metrics from campaign data"""
    summaries = campaign.get("daily_summaries", [])
    if not summaries:
        return {}
    
    total_spend = sum(float(s.get('spend') or 0) for s in summaries)
    total_imp = sum(int(s.get('impressions') or 0) for s in summaries)
    total_click = sum(int(s.get('clicks') or 0) for s in summaries)
    total_conversions = sum(int(s.get('conversions') or 0) for s in summaries)
    total_revenue = sum(float(s.get('revenue') or 0) for s in summaries)
    
    metrics = {}
    
    if total_imp > 0:
        metrics["cpm"] = (total_spend / total_imp) * 1000
        metrics["ctr"] = (total_click / total_imp) * 100
    
    if total_click > 0:
        metrics["cpc"] = total_spend / total_click
    
    if total_spend > 0:
        metrics["roas"] = total_revenue / total_spend
    
    if total_conversions > 0:
        metrics["cpa"] = total_spend / total_conversions
    
    # Get from campaign if available
    for key in ["reach", "frequency", "clicks", "impressions"]:
        if key in campaign:
            metrics[key] = float(campaign.get(key) or 0)
    
    return metrics

def meets_objective_threshold(kpi: str, value: float, objective_type: str) -> bool:
    """Check if KPI meets objective-specific threshold"""
    thresholds = OBJECTIVE_THRESHOLDS.get(objective_type, {})
    threshold = thresholds.get(kpi.lower())
    
    if threshold is None:
        return True  # No threshold defined
    
    if kpi.lower() in ["cpm", "cpc", "cpa", "cpl", "frequency"]:
        return value <= threshold  # Lower is better
    else:
        return value >= threshold  # Higher is better

def get_objective_thresholds(objective_type: str) -> dict:
    """Get all thresholds for an objective type"""
    return OBJECTIVE_THRESHOLDS.get(objective_type, {})

def calculate_objective_impact(objective_type: str, kpi: str) -> float:
    """Calculate impact score based on objective and KPI"""
    impact_weights = {
        "AWARENESS": {"cpm": 0.8, "reach": 0.9, "frequency": 0.7, "ctr": 0.3},
        "CONSIDERATION": {"ctr": 0.9, "cpc": 0.7, "clicks": 0.6, "cpl": 0.8},
        "CONVERSION": {"roas": 1.0, "cpa": 0.9, "conversion_rate": 0.8, "ctr": 0.4}
    }
    
    weights = impact_weights.get(objective_type, {})
    return weights.get(kpi.lower(), 0.5)