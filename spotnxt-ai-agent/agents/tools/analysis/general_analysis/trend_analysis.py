# agents/tools/analysis/trend_analysis.py
import logging
from typing import Dict, Any, List
from datetime import datetime, timedelta
from agents.state import AgentState

# --- AUDIT FLOW LOGGING ---
from utils.audit_logger import get_audit_logger

logger = logging.getLogger(__name__)

async def trend_analysis_node(state: AgentState) -> Dict[str, Any]:
    """
    Calculates Week-over-Week (WoW) trends for key metrics.
    Provides detailed audit flow logging of trend calculations.
    """
    # --- AUDIT LOGGING: Node Start ---
    audit_logger = get_audit_logger()
    campaigns = state.get("meta_ads_data", [])
    
    if audit_logger:
        audit_logger.log_node_start(
            node_name="analyze_trends",
            file_name="trend_analysis.py",
            input_data={
                "campaigns_count": len(campaigns),
                "campaigns_with_dailies": sum(1 for c in campaigns if c.get("daily_summaries"))
            }
        )
        audit_logger.log_processing_step("Calculating Week-over-Week trends...")
    
    logger.info("--- [Audit] Step 2.5: Analyzing Trends (WoW) ---")
    
    trend_results = {}
    campaigns_analyzed = 0

    for campaign in campaigns:
        c_id = campaign.get("id")
        c_name = campaign.get("name") or campaign.get("campaignName") or "Unknown"
        summaries = campaign.get("daily_summaries", [])
        
        if not summaries:
            if audit_logger:
                audit_logger.log_processing_step(f"Skipping '{c_name[:30]}' - no daily data")
            continue

        # Sort by date
        sorted_data = sorted(summaries, key=lambda x: x['date'])
        
        # We need at least 2 days of data to show a "trend", 
        # but ideally 7-14 days for WoW. 
        # For MVP, we split data into "Recent Half" vs "Older Half" if dates aren't perfect.
        mid_point = len(sorted_data) // 2
        if mid_point < 1:
            continue

        recent_data = sorted_data[mid_point:]
        older_data = sorted_data[:mid_point]

        # Helper to sum metrics
        def calc_metrics(data_slice):
            spend = sum(float(x.get('spend') or 0) for x in data_slice)
            imps = sum(int(x.get('impressions') or 0) for x in data_slice)
            clicks = sum(int(x.get('clicks') or 0) for x in data_slice)
            
            cpm = (spend / imps * 1000) if imps > 0 else 0.0
            ctr = (clicks / imps * 100) if imps > 0 else 0.0
            cpc = (spend / clicks) if clicks > 0 else 0.0
            
            return {"cpm": cpm, "ctr": ctr, "cpc": cpc}

        current = calc_metrics(recent_data)
        previous = calc_metrics(older_data)

        # Calculate % Change
        def get_change(curr, prev):
            if prev == 0: return 0.0
            return ((curr - prev) / prev) * 100

        trend_results[c_id] = {
            "cpm": {"current": current['cpm'], "change_percent": get_change(current['cpm'], previous['cpm'])},
            "ctr": {"current": current['ctr'], "change_percent": get_change(current['ctr'], previous['ctr'])},
            "cpc": {"current": current['cpc'], "change_percent": get_change(current['cpc'], previous['cpc'])},
        }
        campaigns_analyzed += 1
        
        if audit_logger:
            ctr_change = get_change(current['ctr'], previous['ctr'])
            direction = "↑" if ctr_change > 0 else "↓" if ctr_change < 0 else "→"
            audit_logger.log_processing_step(f"'{c_name[:25]}': CTR {direction} {abs(ctr_change):.1f}%")

    # --- AUDIT LOGGING: Complete ---
    if audit_logger:
        audit_logger.log_node_complete(
            node_name="analyze_trends",
            output_data={
                "campaigns_analyzed": campaigns_analyzed,
                "trend_metrics": ["CPM", "CTR", "CPC"],
                "sample_result": list(trend_results.values())[0] if trend_results else None
            },
            success=True
        )

    return {"trend_analysis_results": trend_results}