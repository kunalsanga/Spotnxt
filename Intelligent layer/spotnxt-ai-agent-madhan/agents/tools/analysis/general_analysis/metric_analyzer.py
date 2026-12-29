import logging
from typing import Dict, Any, List
from langchain_core.runnables import RunnableConfig
from agents.state import AgentState
from agents.utils import get_task_logger
from utils.currency import get_currency_symbol

# --- AUDIT FLOW LOGGING ---
from utils.audit_logger import get_audit_logger

logger = logging.getLogger(__name__)

async def metric_analyzer_node(state: AgentState, config: RunnableConfig) -> Dict[str, Any]:
    """
    Step 2: Calculate aggregate metrics (Spend, CTR, ROAS).
    Provides detailed audit flow logging of metric calculations.
    """
    status_logger = get_task_logger(config)
    await status_logger.start_step("Analyzing Metrics")
    
    # --- AUDIT LOGGING: Node Start ---
    audit_logger = get_audit_logger()
    campaigns = state.get("meta_ads_data", [])
    currency_code = state.get("ad_account_currency", "USD")
    symbol = get_currency_symbol(currency_code)
    
    # Calculate total data points for logging
    total_daily_summaries = sum(len(c.get("daily_summaries", [])) for c in campaigns)
    
    if audit_logger:
        audit_logger.log_node_start(
            node_name="analyze_metrics",
            file_name="metric_analyzer.py",
            input_data={
                "campaigns_count": len(campaigns),
                "daily_data_points": total_daily_summaries
            }
        )
    
    if not campaigns:
        if audit_logger:
            audit_logger.log_decision("Data Check", "No campaigns - returning empty table")
            audit_logger.log_node_complete(
                node_name="analyze_metrics",
                output_data={"metrics_calculated": 0},
                success=True
            )
        return {"campaign_overview_table": []}

    if audit_logger:
        audit_logger.log_processing_step("Aggregating spend, impressions, clicks, revenue...")

    # Initialize totals
    totals = {"spend": 0.0, "impressions": 0, "clicks": 0, "revenue": 0.0}

    # Aggregation Loop
    for c in campaigns:
        for day in c.get("daily_summaries", []):
            totals["spend"] += float(day.get("spend") or 0)
            totals["impressions"] += int(day.get("impressions") or 0)
            totals["clicks"] += int(day.get("clicks") or 0)
            totals["revenue"] += float(day.get("revenue") or 0)

    # Metric Math
    spend = totals["spend"]
    imps = totals["impressions"]
    clicks = totals["clicks"]
    rev = totals["revenue"]

    if audit_logger:
        audit_logger.log_processing_step(f"Totals: {symbol}{spend:.2f} spend, {imps:,} impressions, {clicks:,} clicks")

    ctr = (clicks / imps * 100) if imps > 0 else 0.0
    roas = (rev / spend) if spend > 0 else 0.0
    
    if audit_logger:
        audit_logger.log_processing_step(f"Calculated: CTR={ctr:.2f}%, ROAS={roas:.2f}x")
    
    # Verdict Logic
    def get_verdict(metric, val):
        if metric == "ctr": return "Low" if val < 1.0 else "Good"
        if metric == "roas": return "Poor" if val < 2.0 else "Excellent"
        return "Average"

    # Build Table
    overview = [
        {"metric": "Total Spend", "result": f"{symbol}{spend:,.2f}", "verdict": "N/A"},
        {"metric": "CTR", "result": f"{ctr:.2f}%", "verdict": get_verdict("ctr", ctr)},
        {"metric": "ROAS", "result": f"{roas:.2f}x", "verdict": get_verdict("roas", roas)},
        {"metric": "Impressions", "result": f"{imps:,}", "verdict": "Good Reach"}
    ]
    
    # --- AUDIT LOGGING: Complete ---
    if audit_logger:
        audit_logger.log_node_complete(
            node_name="analyze_metrics",
            output_data={
                "metrics_table": overview,
                "total_spend": f"{symbol}{spend:,.2f}",
                "ctr": f"{ctr:.2f}% ({get_verdict('ctr', ctr)})",
                "roas": f"{roas:.2f}x ({get_verdict('roas', roas)})"
            },
            success=True
        )
    
    await status_logger.complete_step("Metrics aggregation complete.")
    return {"campaign_overview_table": overview}