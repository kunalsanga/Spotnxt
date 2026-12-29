# services/agent_executor_service.py
import logging
from uuid import UUID
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func

from db.session import AsyncSessionLocal
from models.agent_task import AgentTask
from models.recommendation import Recommendation
from models.meta.ad_accounts import MetaAdAccount
from services.meta.meta_api import MetaAdsService, MetaAPIError

logger = logging.getLogger(__name__)

async def execute_recommendation_task(recommendation_id: UUID, user_id: int):
    """
    [NEW] Background task to execute a single, approved recommendation.
    This calls your 'services/meta_api.py'.
    """
    logger.info(f"--- 🚀 Executer (NEW WORKFLOW) started for recommendation {recommendation_id} ---")
    print(f"DEBUG: EXECUTER task started for rec {recommendation_id}")
    
    meta_service = MetaAdsService() # Instantiate your API client
    
    async with AsyncSessionLocal() as db:
        
        rec = await db.get(Recommendation, recommendation_id)
        
        if not rec or rec.user_id != user_id:
            logger.error(f"Invalid recommendation {recommendation_id} or user {user_id} in executor.")
            return
            
        if rec.status != "approved":
            logger.error(f"Executor: Recommendation {recommendation_id} is not in 'approved' state (status: {rec.status}). Aborting.")
            return

        try:
            rec.status = "executing"
            await db.commit()
            print(f"DEBUG: EXECUTER: Set rec {recommendation_id} to 'executing'")
            
            # --- Get User's Token ---
            source_task = await db.get(AgentTask, rec.source_task_id)
            if not source_task:
                 raise ValueError(f"Could not find source task {rec.source_task_id}")
                 
            ad_account = await db.scalar(
                select(MetaAdAccount).where(
                    MetaAdAccount.fb_account_id == source_task.ad_account_id,
                    MetaAdAccount.user_id == user_id
                )
            )
            if not ad_account or not ad_account.access_token:
                raise ValueError("Could not find valid access token for execution.")
            
            access_token = ad_account.access_token
            ad_account_id_str = ad_account.fb_account_id # The "act_..." string
            
            # --- THIS IS THE ACTION HUB ---
            
            # Example: "CAMPAIGN_STATUS_CHANGE"
            if rec.type == "CAMPAIGN_STATUS_CHANGE":
                target_fb_id = rec.target_entity.get("fb_campaign_id") # <-- Use the FB ID
                new_status = rec.payload.get("recommended_value", {}).get("status")
                
                if not target_fb_id or not new_status:
                    raise ValueError("Missing 'target_fb_id' or 'new_status' in payload")

                logger.info(f"EXECUTING: Change status of {target_fb_id} to {new_status}")
                print(f"DEBUG: EXECUTER: Calling Meta API to change status of {target_fb_id} to {new_status}")
                
                # Use the generic client request
                await meta_service.client.request(
                    "POST",
                    f"/{target_fb_id}",
                    data={"status": new_status, "access_token": access_token}
                )

            # Example: "CAMPAIGN_CREATION"
            elif rec.type == "CAMPAIGN_CREATION":
                plan = rec.payload.get("recommended_value", {})
                if not plan:
                    raise ValueError("Missing 'recommended_value' payload for campaign creation")

                logger.info(f"EXECUTING: Create campaign '{plan.get('name')}'")
                print(f"DEBUG: EXECUTER: Calling Meta API to create campaign '{plan.get('name')}'")

                # Use the specific function from your MetaAdsService
                await meta_service.create_meta_ad_campaign(
                    ad_account_id=ad_account_id_str,
                    access_token=access_token,
                    campaign_details=plan # Assumes 'plan' matches the required dict structure
                )

            else:
                logger.error(f"No executor implemented for type: {rec.type}")
                raise NotImplementedError(f"No executor implemented for type: {rec.type}")

            # If successful:
            rec.status = "executed"
            rec.executed_at = func.now() # Record execution time
            await db.commit()
            logger.info(f"--- ✅ Executer finished for recommendation {recommendation_id} ---")
            print(f"DEBUG: EXECUTER: Successfully executed rec {recommendation_id}")
        
        except Exception as e:
            logger.error(f"--- ❌ Execution failed for rec {recommendation_id}: {e} ---", exc_info=True)
            print(f"DEBUG: EXECUTER: FAILED to execute rec {recommendation_id}: {e}")
            rec.status = "failed"
            # Save the error message to the recommendation for debugging
            rec.reasoning = f"{rec.reasoning or ''}\n\n---\n**Execution Failed:** {str(e)}"
            await db.commit()