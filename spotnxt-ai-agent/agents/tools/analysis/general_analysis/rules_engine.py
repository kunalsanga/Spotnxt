import logging
from typing import Dict, Any, List
from langchain_core.runnables import RunnableConfig
from agents.state import AgentState
from agents.utils import get_task_logger
from utils.currency import get_currency_symbol

# --- AUDIT FLOW LOGGING ---
from utils.audit_logger import get_audit_logger

# Optional: Import DB models if you want to load dynamic rules later
try:
    from db.session import SessionLocal
    from models.learning import RuleDefinition
    HAS_DB = True
except ImportError:
    HAS_DB = False

logger = logging.getLogger(__name__)

# --- HELPER: LOGIC EVALUATOR ---
def evaluate_condition(value: float, operator: str, threshold: float) -> bool:
    if operator == ">": return value > threshold
    if operator == "<": return value < threshold
    if operator == ">=": return value >= threshold
    if operator == "<=": return value <= threshold
    return False

# --- HELPER: METRIC CALCULATOR ---
def _calculate_metric_for_rules(campaign: Dict, metric_name: str) -> float:
    """Calculates specific metrics from daily summaries."""
    summaries = campaign.get("daily_summaries", [])
    
    spend = sum(float(s.get("spend") or 0) for s in summaries)
    imps = sum(int(s.get("impressions") or 0) for s in summaries)
    clicks = sum(int(s.get("clicks") or 0) for s in summaries)
    results = sum(float(s.get("conversions") or s.get("results") or 0) for s in summaries)
    value = sum(float(s.get("purchase_value") or 0) for s in summaries)
    
    # Avoid Division by Zero errors
    if metric_name == "cpm": 
        return (spend / imps * 1000) if imps > 0 else 0.0
    if metric_name == "ctr": 
        return (clicks / imps * 100) if imps > 0 else 0.0
    if metric_name == "cpc": 
        return (spend / clicks) if clicks > 0 else 0.0
    if metric_name == "roas": 
        return (value / spend) if spend > 0 else 0.0
    if metric_name in ["cpa", "cpl"]: 
        return (spend / results) if results > 0 else 0.0
    if metric_name == "frequency":
        freqs = [float(s.get("frequency") or 0) for s in summaries if s.get("frequency")]
        return sum(freqs) / len(freqs) if freqs else 0.0
        
    return 0.0

# --- MAIN NODE ---
async def rules_engine_node(state: AgentState, config: RunnableConfig) -> Dict[str, Any]:
    """
    Evaluates campaigns against defined rules/benchmarks.
    Provides detailed audit flow logging of rule violations and diagnostics.
    """
    # --- AUDIT LOGGING: Node Start ---
    audit_logger = get_audit_logger()
    
    status_logger = get_task_logger(config)
    await status_logger.start_step("Running Rules Engine")
    
    logger.info("--- 🔍 [DEBUG] Starting Rules Engine ---")
    
    campaigns = state.get("meta_ads_data", [])
    objective_analysis = state.get("objective_analysis", [])
    currency_code = state.get("ad_account_currency", "USD")
    symbol = get_currency_symbol(currency_code)
    
    if audit_logger:
        audit_logger.log_node_start(
            node_name="run_diagnostics",
            file_name="rules_engine.py",
            input_data={
                "campaigns_count": len(campaigns),
                "objective_analysis_count": len(objective_analysis)
            }
        )
        audit_logger.log_processing_step("Loading diagnostic rules...")
    
    logger.info(f"🔍 [DEBUG] Campaigns to analyze: {len(campaigns)}")
    logger.info(f"🔍 [DEBUG] Objective Analysis entries: {len(objective_analysis)}")
    
    if not objective_analysis:
        logger.error("🔍 [DEBUG] CRITICAL: No Objective Analysis found! Rules will likely fail to match.")
        if audit_logger:
            audit_logger.log_processing_step("⚠️ WARNING: No objective analysis - rule matching may fail")

    issues = []
    
    # --- 1. DEFINE RULES (Expanded for all stages) ---
    # In a real app, fetch these from DB. Here we use robust defaults.
    rules = [
        # AWARENESS RULES
        {"name": "High Cost to Show Ad — Audience May Be Too Narrow", "metric": "cpm", "op": ">", "limit": 25.0, "objs": ["AWARENESS"], "fix": "Try broader audience targeting or test different creative styles to lower costs."},
        {"name": "Same People Seeing Your Ad Too Often", "metric": "frequency", "op": ">", "limit": 4.0, "objs": ["AWARENESS", "CONVERSION"], "fix": "Create new versions of your ad or show it to a different audience."},
        
        # CONSIDERATION RULES
        {"name": "Low Click Rate — Ad Not Grabbing Attention", "metric": "ctr", "op": "<", "limit": 1.0, "objs": ["CONSIDERATION", "CONVERSION", "AWARENESS"], "fix": "Change your headline, image, or the first thing the viewer sees to make it more eye-catching."},
        {"name": "Each Click Costs Too Much", "metric": "cpc", "op": ">", "limit": 2.50, "objs": ["CONSIDERATION"], "fix": "Improve how relevant your ad is to the audience, or try targeting different people."},
        
        # CONVERSION RULES
        {"name": "Low Return on Ad Spend — Not Getting Enough Sales", "metric": "roas", "op": "<", "limit": 2.0, "objs": ["CONVERSION"], "fix": "Check your landing page and offer — make sure what you promise in the ad matches what visitors see."},
        {"name": "Each Customer Costs Too Much to Acquire", "metric": "cpa", "op": ">", "limit": 50.0, "objs": ["CONVERSION"], "fix": "Focus budget on the ads and audiences bringing actual customers, and pause the rest."}
    ]
    
    if audit_logger:
        audit_logger.log_processing_step(f"Loaded {len(rules)} diagnostic rules")

    violations_by_type = {"Critical": 0, "Warning": 0}

    # --- 2. EVALUATION LOOP ---
    for i, campaign in enumerate(campaigns):
        # Handle Name/ID robustly
        c_id = str(campaign.get("id") or campaign.get("fb_campaign_id"))
        c_name = campaign.get("name") or campaign.get("campaignName") or "Unknown"
        
        logger.info(f"--- 🔍 [DEBUG] Processing Campaign #{i+1}: {c_name} (ID: {c_id}) ---")

        # Match Campaign to Objective
        obj_data = next((o for o in objective_analysis if str(o["campaign_id"]) == c_id), None)
        obj_type = obj_data["objective_type"] if obj_data else "UNKNOWN"
        logger.info(f"🔍 [DEBUG] Identified Objective: {obj_type}")

        # Calculate ALL potential metrics for this campaign
        summaries = campaign.get("daily_summaries", [])
        total_spend = sum(float(s.get("spend") or 0) for s in summaries)
        total_impressions = sum(int(s.get("impressions") or 0) for s in summaries)
        
        metrics = {
            "cpm": _calculate_metric_for_rules(campaign, "cpm"),
            "ctr": _calculate_metric_for_rules(campaign, "ctr"),
            "cpc": _calculate_metric_for_rules(campaign, "cpc"),
            "roas": _calculate_metric_for_rules(campaign, "roas"),
            "cpa": _calculate_metric_for_rules(campaign, "cpa"),
            "frequency": _calculate_metric_for_rules(campaign, "frequency"),
        }
        
        logger.info(f"🔍 [DEBUG] Calculated Metrics: CPM={symbol}{metrics['cpm']:.2f}, CTR={metrics['ctr']:.2f}%, ROAS={metrics['roas']:.2f}, CPA={symbol}{metrics['cpa']:.2f}")

        # --- ZERO-DATA GUARD ---
        # If campaign has no spend AND no impressions, it hasn't delivered yet.
        # Don't run metric-based rules — they'd produce false positives.
        if total_spend == 0 and total_impressions == 0:
            violations_by_type["Critical"] += 1
            issues.append({
                "campaign": c_name,
                "objective": obj_type,
                "issue": "Campaign Not Delivering — No Impressions Yet",
                "severity": "Critical",
                "evidence": f"Spend is 0 and Impressions is 0 — campaign has not started delivering",
                "fix": "Check: (1) Is the campaign turned ON? (2) Is the daily budget set? (3) Is the ad still pending Meta review? (4) Is the payment method valid?",
                "why": "Your campaign hasn't shown any ads yet. This is usually a setup or billing issue, not a creative problem."
            })
            if audit_logger:
                audit_logger.log_processing_step(f"'{c_name[:25]}' ({obj_type}): ⚠️ Not delivering ({symbol}0 spend, 0 impressions)")
            continue
        
        # --- LOW-DATA GUARD ---
        # If campaign has very few impressions, flag it explicitly
        if total_impressions > 0 and total_impressions < 100:
            issues.append({
                "campaign": c_name,
                "objective": obj_type,
                "issue": "Not Enough Data Yet — Too Few Impressions",
                "severity": "Warning",
                "evidence": f"Only {total_impressions} impressions so far — need at least 100 for reliable analysis",
                "fix": "Let the campaign run for 2-3 more days to gather enough data. If no improvement after 500 impressions, review the creative.",
                "why": f"Your ad has only been shown {total_impressions} times. That's not enough to know if it's working."
            })
            violations_by_type["Warning"] += 1

        # Check against Rules
        campaign_violations = 0
        for rule in rules:
            # Skip rules that don't apply to this objective
            if obj_type not in rule["objs"]:
                continue
            
            target_metric = rule["metric"]
            current_val = metrics.get(target_metric, 0.0)
            
            # Evaluate
            is_violated = evaluate_condition(current_val, rule["op"], rule["limit"])
            
            if is_violated:
                severity = "Critical" if "Cost" in rule["name"] or "Low" in rule["name"] else "Warning"
                violations_by_type[severity] += 1
                campaign_violations += 1
                
                logger.warning(f"🔍 [DEBUG] ❌ VIOLATION: {rule['name']} (Val: {current_val:.2f} {rule['op']} {rule['limit']})")
                
                evidence_val = f"{symbol}{current_val:.2f}" if target_metric in ["cpm", "cpc", "cpa"] else f"{current_val:.2f}"
                limit_val = f"{symbol}{rule['limit']}" if target_metric in ["cpm", "cpc", "cpa"] else f"{rule['limit']}"

                issues.append({
                    "campaign": c_name,
                    "objective": obj_type,
                    "issue": rule["name"],
                    "severity": severity,
                    "evidence": f"{target_metric.upper()} is {evidence_val} (Limit: {limit_val})",
                    "fix": rule.get("fix", "Check settings.")
                })
        
        # Log per-campaign summary
        if audit_logger:
            if campaign_violations > 0:
                audit_logger.log_processing_step(f"'{c_name[:25]}' ({obj_type}): ❌ {campaign_violations} violation(s)")
            else:
                audit_logger.log_processing_step(f"'{c_name[:25]}' ({obj_type}): ✅ All rules passed")

    # --- AUDIT LOGGING: Complete ---
    if audit_logger:
        audit_logger.log_node_complete(
            node_name="run_diagnostics",
            output_data={
                "total_issues": len(issues),
                "critical_count": violations_by_type["Critical"],
                "warning_count": violations_by_type["Warning"],
                "sample_issues": [i["issue"] for i in issues[:3]] if issues else ["None"]
            },
            success=True
        )

    logger.info(f"🔍 [DEBUG] Rules Engine Finished. Total Issues Found: {len(issues)}")
    
    await status_logger.complete_step(f"Found {len(issues)} diagnosis issues.")
    return {"objective_aware_issues": issues}