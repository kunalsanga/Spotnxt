import logging
from agents.state import AgentState

# --- AUDIT FLOW LOGGING ---
from utils.audit_logger import get_audit_logger

logger = logging.getLogger(__name__)

def _get_target_kpis(objective_type: str, raw_objective: str) -> list:
    return {
        "AWARENESS": ["cpm", "reach", "frequency", "video_views"],
        "CONSIDERATION": ["ctr", "cpc", "clicks", "engagement_rate"],
        "CONVERSION": ["roas", "cpa", "conversions", "revenue"],
    }.get(objective_type, ["spend", "impressions"])

def _get_success_metrics(objective_type: str) -> dict:
    return {
        "AWARENESS": {"primary": "cpm", "secondary": ["reach", "frequency"]},
        "CONSIDERATION": {"primary": "ctr", "secondary": ["cpc", "clicks"]},
        "CONVERSION": {"primary": "roas", "secondary": ["cpa", "conversion_rate"]},
    }.get(objective_type, {})

def _get_audit_weights(objective_type: str) -> dict:
    return {
        "AWARENESS": {"creative": 0.4, "targeting": 0.3, "budget": 0.2, "placement": 0.1},
        "CONSIDERATION": {"creative": 0.5, "targeting": 0.3, "landing_page": 0.2},
        "CONVERSION": {"creative": 0.3, "targeting": 0.3, "landing_page": 0.2, "audience": 0.2},
    }.get(objective_type, {"creative": 0.3, "targeting": 0.3, "budget": 0.4})

async def classify_campaign_objective_node(state: AgentState):
    """
    Classifies campaigns by marketing funnel stage (AWARENESS/CONSIDERATION/CONVERSION).
    Provides detailed audit flow logging of classification decisions.
    """
    # --- AUDIT LOGGING: Node Start ---
    audit_logger = get_audit_logger()
    
    logger.info("--- 🔍 [DEBUG] Starting Objective Classifier Node ---")
    
    new_state = dict(state)
    campaigns = new_state.get("meta_ads_data", [])
    
    if audit_logger:
        audit_logger.log_node_start(
            node_name="classify_objective",
            file_name="objective_classifier.py",
            input_data={
                "campaigns_count": len(campaigns)
            }
        )
        audit_logger.log_processing_step("Analyzing campaign objectives for funnel classification...")
    
    logger.info(f"🔍 [DEBUG] Campaigns found in state: {len(campaigns)}")
    
    objective_analysis = []
    classification_summary = {"AWARENESS": 0, "CONSIDERATION": 0, "CONVERSION": 0, "UNKNOWN": 0}

    for i, campaign in enumerate(campaigns):
        campaign_id = str(campaign.get("id"))
        
        # LOGGING THE KEYS TO FIND THE BUG
        logger.info(f"🔍 [DEBUG] Processing Campaign #{i+1} (ID: {campaign_id})")
        logger.info(f"🔍 [DEBUG] Available Keys: {list(campaign.keys())}")
        
        # Handle 'campaignName' vs 'name'
        campaign_name = campaign.get("name") or campaign.get("campaignName") or "Unknown"
        logger.info(f"🔍 [DEBUG] Extracted Name: '{campaign_name}'")

        raw_objective = (campaign.get("objective") or "").upper()
        logger.info(f"🔍 [DEBUG] Raw Objective: '{raw_objective}'")

        objective_type = "UNKNOWN"
        if any(k in raw_objective for k in ["OUTCOME_AWARENESS", "AWARENESS", "BRAND_AWARENESS", "REACH"]):
            objective_type = "AWARENESS"
        elif any(k in raw_objective for k in ["TRAFFIC", "ENGAGEMENT", "LEAD", "APP"]):
            objective_type = "CONSIDERATION"
        elif any(k in raw_objective for k in ["CONVERSION", "PURCHASE", "SALES", "CATALOG", "OUTCOME_SALES"]):
            objective_type = "CONVERSION"
        
        classification_summary[objective_type] += 1
        
        # --- AUDIT LOGGING: Per-campaign decision ---
        if audit_logger:
            audit_logger.log_processing_step(
                f"'{campaign_name[:30]}' → {objective_type} (raw: {raw_objective[:20] if raw_objective else 'N/A'})"
            )
            
        logger.info(f"🔍 [DEBUG] Classified As: {objective_type}")

        objective_analysis.append({
            "campaign_id": campaign_id,
            "campaign_name": campaign_name,
            "raw_objective": raw_objective,
            "objective_type": objective_type,
            "primary_kpi": _get_success_metrics(objective_type).get("primary", "N/A"),
            "target_kpis": _get_target_kpis(objective_type, raw_objective),
            "audit_weight": _get_audit_weights(objective_type),
        })

    # --- AUDIT LOGGING: Complete ---
    if audit_logger:
        audit_logger.log_node_complete(
            node_name="classify_objective",
            output_data={
                "campaigns_classified": len(objective_analysis),
                "awareness_count": classification_summary["AWARENESS"],
                "consideration_count": classification_summary["CONSIDERATION"],
                "conversion_count": classification_summary["CONVERSION"],
                "unknown_count": classification_summary["UNKNOWN"]
            },
            success=True
        )

    logger.info(f"🔍 [DEBUG] Classification Complete. Analysis count: {len(objective_analysis)}")
    new_state["objective_analysis"] = objective_analysis
    return new_state
