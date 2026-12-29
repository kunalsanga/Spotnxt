# agents/tools/budget/budget_reallocator.py
import logging
from typing import Dict, Any, List
from langchain_core.runnables import RunnableConfig
from agents.state import AgentState
from agents.utils import get_task_logger

logger = logging.getLogger(__name__)

async def budget_reallocator_node(state: AgentState, config: RunnableConfig) -> Dict[str, Any]:
    """
    Analyzes campaigns and proposes budget adjustments based on ROAS.
    Strategy: 'Surfing' (Scale Winners, Cut Losers).
    """
    status_logger = get_task_logger(config)
    await status_logger.start_step("Calculating Budget Plan")
    
    campaigns = state.get("meta_ads_data", [])
    if not campaigns:
        await status_logger.add_detail("No active campaigns to optimize.", icon="⚠️")
        return {"budget_proposal": []}

    proposal = []

    for c in campaigns:
        c_id = c.get("id")
        name = c.get("name")
        # Get last 3 days of data for stability (mock logic)
        summaries = c.get("daily_summaries", [])
        
        # Safe aggregation
        total_spend = sum(float(s.get('spend') or 0) for s in summaries)
        total_rev = sum(float(s.get('revenue') or 0) for s in summaries)
        
        roas = (total_rev / total_spend) if total_spend > 0 else 0.0
        current_budget = 50.0 # Mock: In real app, fetch 'daily_budget' from campaign object
        
        action = "HOLD"
        reason = "ROAS is stable"
        new_budget = current_budget

        # --- THE STRATEGY ---
        if roas > 3.0:
            # SCALING: Increase by 20%
            action = "INCREASE"
            new_budget = current_budget * 1.20
            reason = f"High ROAS ({roas:.2f}x). Scaling up."
        elif roas < 1.0 and total_spend > 50:
            # CUTTING: Decrease by 20%
            action = "DECREASE"
            new_budget = current_budget * 0.80
            reason = f"Low ROAS ({roas:.2f}x). Reducing waste."
        
        if action != "HOLD":
            proposal.append({
                "campaign_id": c_id,
                "campaign_name": name,
                "current_roas": roas,
                "action": action,
                "proposed_budget": round(new_budget, 2),
                "reason": reason
            })

    await status_logger.complete_step(f"Generated {len(proposal)} budget suggestions.")
    return {"budget_proposal": proposal}