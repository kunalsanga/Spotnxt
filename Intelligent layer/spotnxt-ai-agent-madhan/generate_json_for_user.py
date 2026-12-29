import asyncio
import json
import logging
import uuid
from typing import Dict, Any, List
from agents.subgraphs.audit import audit_workflow, AgentState
from services.meta.meta_api import MetaAdsService
from agents.tools.analysis.general_analysis.meta_ads_audit import _get_credentials
from langchain_core.runnables import RunnableConfig
from models.agent_task import AgentTask
from db.session import AsyncSessionLocal

# Setup logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("audit_debug")

async def main():
    ad_account_id = "act_303164269453007"
    user_id = 30
    campaign_id = "120239794544260706"
    
    # Create a dummy task in DB to satisfy foreign key constraints in creative analysis
    task_id = uuid.uuid4()
    async with AsyncSessionLocal() as db:
        new_task = AgentTask(id=task_id, user_id=user_id, status="PROCESSING")
        db.add(new_task)
        await db.commit()
        logger.info(f"Created dummy task: {task_id}")
            
    # setup state WITHOUT meta_ads_data to trigger real fetch in meta_ads_audit_node
    # We only provide the config with target campaign_id
    state: AgentState = {
        "task_id": str(task_id),
        "ad_account_id": ad_account_id,
        "user_id": user_id,
        "config": {
            "campaign_ids": [campaign_id]
        },
        "mode": "normal_audit",
        "ad_account_currency": "USD", 
        "ad_account_timezone": "UTC"  
    }
    
    config = {"configurable": {"thread_id": "manual_real_fetch_check", "user_id": user_id}}
    
    # Invoke Graph 
    logger.info("Running Audit Workflow (Real Fetch)...")
    result = await audit_workflow.ainvoke(state, config)
    
    # Verify demographics in the resulting state
    demos = result.get("audience_demographics_list", [])
    logger.info(f"VERIFICATION: Found {len(demos)} demographic records in final state.")
    
    # Output JSON
    report = result.get("audit_report", "No report generated")
    print("--- AUDIT REPORT JSON ---")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    
    with open("audit_real_fetch.json", "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)
            
if __name__ == "__main__":
    asyncio.run(main())
