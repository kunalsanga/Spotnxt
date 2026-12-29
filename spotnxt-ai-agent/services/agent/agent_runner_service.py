import logging
import json
import asyncio
import traceback
from uuid import UUID
from typing import Dict, Any, Optional

from db.session import AsyncSessionLocal
from sqlalchemy import select
from models.agent_task import AgentTask
from models.meta.ad_accounts import MetaAdAccount
from models.brand_profile import BrandProfile
from services import chat_history as chat_service
from services.agent import agent_task_service
from agents.main_graph import master_graph

# LangChain Imports
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage

logger = logging.getLogger(__name__)

class SimpleUser:
    """Helper to pass User ID to service functions."""
    def __init__(self, user_id):
        self.id = user_id

async def run_background_integrated_flow(
    task_id: UUID,
    conversation_id: int,
    user_id: UUID,
    payload_dict: Dict[str, Any]
):
    """
    Background worker that runs the agent logic and updates the Task DB.
    Uses DECOUPLED SESSIONS to prevent DB timeouts during long AI calls.
    """
    logger.info(f"--- 🚀 [Background] Starting Task {task_id} for Thread {conversation_id} ---")
    
    initial_state = {}
    audit_report = None
    budget_plan = None
    db_messages = []
    log_id = None
    
    # --------------------------------------------------------------------------
    # 1. SETUP SESSION (SHORT-LIVED)
    # --------------------------------------------------------------------------
    async with AsyncSessionLocal() as db:
        try:
            task = await agent_task_service.get_task_by_id_async(db, task_id, user_id)
            if not task:
                logger.error(f"Task {task_id} not found in background runner.")
                return
            
            from services.plan_service import reserve_credits_async, commit_credits_async, refund_credits_async
            from fastapi import HTTPException
            from models.user import User
            from models.subscription import PlanTier
            from sqlalchemy.orm import selectinload
            
            # Get User to check tier (eager load plan to prevent greenlet error)
            u_result = await db.execute(
                select(User).options(selectinload(User.plan)).filter(User.id == task.user_id)
            )
            user_obj = u_result.scalar_one_or_none()
            
            user_tier = "STARTER"
            user_currency = "INR"
            if user_obj and user_obj.plan:
                # PlanTier is an Enum, we want the name string
                user_tier = user_obj.plan.tier.name if hasattr(user_obj.plan.tier, 'name') else str(user_obj.plan.tier)
                user_currency = getattr(user_obj.plan, "currency", "INR")
            
            workflow_name = "chat_query"
            if task.task_type == "DOCUMENT":
                workflow_name = "upload_analysis"
            elif task.task_type == "AUDIT":
                # Determine audit depth/cost based on user tier
                if user_obj and getattr(user_obj.plan, "tier", PlanTier.STARTER) == PlanTier.STARTER:
                    workflow_name = "starter_audit"
                else:
                    workflow_name = "full_audit"
            
            try:
                log_entry = await reserve_credits_async(db, task.user_id, workflow_name)
                log_id = log_entry.id
            except HTTPException as e:
                logger.error(f"Credit reservation failed for {task_id}: {e.detail}")
                await agent_task_service.fail_task_async(db, task_id, f"Credit Error: {e.detail}")
                return
                
            task.status = "PROCESSING"
            await db.commit()

            # Retrieve Metadata needed for AI context
            audit_report = await chat_service.get_last_audit_report(db, conversation_id)
            budget_plan = await chat_service.get_last_budget_plan(db, conversation_id)
            db_messages = await chat_service.get_conversation_history_async(db, conversation_id)
            
            ad_account_id = payload_dict.get("ad_account_id")
            currency = None
            timezone = None
            access_token = None
            pixel_id = None
            if ad_account_id:
                acct_result = await db.execute(
                    select(MetaAdAccount).where(
                        MetaAdAccount.fb_account_id == ad_account_id,
                        MetaAdAccount.user_id == user_id
                    )
                )
                ad_acct = acct_result.scalar_one_or_none()
                if ad_acct:
                    currency = ad_acct.currency
                    timezone = ad_acct.timezone
                    access_token = ad_acct.access_token
                    pixel_id = getattr(ad_acct, "pixel_id", None)
                    logger.info(f"[Background] Found ad account {ad_account_id}: currency={currency}, tz={timezone}")

            # Fetch Brand Profile if provided
            brand_profile_id = payload_dict.get("brand_profile_id")
            brand_data = None
            if brand_profile_id:
                try:
                    bp_result = await db.execute(
                        select(BrandProfile).where(
                            BrandProfile.id == brand_profile_id,
                            BrandProfile.user_id == user_id
                        )
                    )
                    bp = bp_result.scalar_one_or_none()
                    if bp:
                        brand_data = {
                            "name": bp.name,
                            "colors": bp.colors,
                            "fonts": f"{bp.primary_font} / {bp.secondary_font}",
                            "adjectives": bp.adjectives,
                            "market_positioning": bp.market_positioning
                        }
                        logger.info(f"[Background] Injected Brand Profile: {bp.name}")
                except Exception as e:
                    logger.error(f"[Background] Failed to fetch brand profile {brand_profile_id}: {e}")

            # Construct initial state (ready for AI)
            start_date = payload_dict.get("start_date")
            end_date = payload_dict.get("end_date")
            date_context = ""
            if start_date and end_date:
                date_context = f"\nCRITICAL: The user has explicitly selected a date filter from {start_date} to {end_date}. YOU MUST strictly limit your analysis, reporting, and insights to this time period ONLY."
            
            persona_instructions = f"""
            You are 'Spot', an optimistic and world-class Digital Marketing Expert.
            TONE: Optimistic, Natural, Concise.
            CONTEXT: You are continuing a conversation.{date_context}
            """
            messages = [SystemMessage(content=persona_instructions)]
            for msg in db_messages:
                if msg.role == "user":
                    messages.append(HumanMessage(content=msg.content))
                elif msg.role == "assistant" and not msg.content.startswith("{"):
                    messages.append(AIMessage(content=msg.content))

            initial_state = {
                "messages": messages,
                "user_id": user_id,
                "conversation_id": conversation_id,
                "task_id": str(task_id),
                "user_tier": user_tier,
                "user_currency": user_currency,
                "ad_account_id": ad_account_id,
                "ad_account_currency": currency,
                "ad_account_timezone": timezone,
                "access_token": access_token,
                "pixel_id": pixel_id,
                "config": payload_dict.get("config", {}),
                "meta_ads_data": payload_dict.get("meta_ads_data", []),
                "start_date": payload_dict.get("start_date"),
                "end_date": payload_dict.get("end_date"),
                "ai_generated_report": audit_report,
                "budget_proposal": budget_plan,
                "brand_profile": brand_data,
            }

            # --- Document/Image Upload Context (Add only if present in payload) ---
            if payload_dict.get("uploaded_document_text"):
                initial_state["uploaded_document_text"] = payload_dict["uploaded_document_text"]
            if payload_dict.get("uploaded_document_metadata"):
                initial_state["uploaded_document_metadata"] = payload_dict["uploaded_document_metadata"]
            if payload_dict.get("uploaded_image_b64"):
                initial_state["uploaded_image_b64"] = payload_dict["uploaded_image_b64"]
            if payload_dict.get("uploaded_document_id"):
                initial_state["uploaded_document_id"] = payload_dict["uploaded_document_id"]
        except Exception as e:
            logger.error(f"Error during runner setup: {e}")
            await db.rollback()
            await agent_task_service.fail_task_async(db, task_id, f"Setup Error: {str(e)}")
            return

    # --------------------------------------------------------------------------
    # 2. AI EXECUTION (NO DB CONNECTION HELD)
    # --------------------------------------------------------------------------
    logger.info(f"--- 🧠 [Background] Agent Thinking (No DB Session Held)... ---")
    import time
    start_time = time.time()
    try:
        result = await master_graph.ainvoke(
            initial_state,
            config={"configurable": {"thread_id": str(conversation_id)}}
        )
        execution_time = time.time() - start_time
    except Exception as e:
        logger.error(f"Error during AI execution: {e}")
        traceback.print_exc()
        async with AsyncSessionLocal() as db:
            from services.plan_service import refund_credits_async
            if log_id:
                await refund_credits_async(db, log_id, error_message=str(e))
            await agent_task_service.fail_task_async(db, task_id, f"AI Error: {str(e)}")
        return

    # --------------------------------------------------------------------------
    # 3. COMPLETION SESSION (SHORT-LIVED)
    # --------------------------------------------------------------------------
    logger.info(f"--- 💾 [Background] Saving Results... ---")
    async with AsyncSessionLocal() as db:
        try:
            safe_user = SimpleUser(user_id)
            assistant_message = result["messages"][-1].content
            
            # A. Save Audit Report
            if result.get("ai_generated_report"):
                await chat_service.add_message_to_conversation_async(
                    db, safe_user, conversation_id, role="assistant",
                    content=json.dumps({"type": "audit_report", "data": result["ai_generated_report"]})
                )
            
            # B. Save Text Response
            await chat_service.add_message_to_conversation_async(
                db, safe_user, conversation_id, role="assistant", content=assistant_message
            )

            # C. Mark Task as COMPLETED
            task = await agent_task_service.get_task_by_id_async(db, task_id, user_id)
            if task:
                task.final_report = {
                    "message": assistant_message,
                    "data": result.get("ai_generated_report", None),
                    "creative": result.get("generated_creative", None),
                    "deep_creative_analysis": result.get("deep_creative_analysis", None),
                    "competitor_analysis": result.get("competitor_recommendations", None),
                    "generated_campaign": result.get("generated_campaign", None),
                }
                task.status = "COMPLETED"
                
            from services.plan_service import commit_credits_async
            if log_id:
                tokens = 0
                model_used = None
                try:
                    last_msg = result["messages"][-1]
                    if hasattr(last_msg, "response_metadata"):
                        meta = last_msg.response_metadata
                        model_used = meta.get("model_name")
                        tokens = meta.get("token_usage", {}).get("total_tokens", 0)
                except Exception:
                    pass
                
                await commit_credits_async(db, log_id, tokens=tokens, model=model_used, execution_time=execution_time)
                
            await db.commit()
            
            logger.info(f"--- ✅ [Background] Task {task_id} Fully Completed ---")

        except Exception as e:
            logger.error(f"Error during runner completion: {e}")
            await db.rollback()
            from services.plan_service import refund_credits_async
            if log_id:
                try:
                    await refund_credits_async(db, log_id, error_message=str(e))
                except:
                    pass
            # Double recovery if the completion session itself fails
            try:
                await agent_task_service.fail_task_async(db, task_id, f"Completion Error: {str(e)}")
            except:
                async with AsyncSessionLocal() as fresh_db:
                    await agent_task_service.fail_task_async(fresh_db, task_id, f"Completion Retry Error: {str(e)}")