import logging
import json
import asyncio
import traceback
import time
from uuid import UUID
from typing import Dict, Any, Optional

from db.session import AsyncSessionLocal
from sqlalchemy import select
from models.agent_task import AgentTask
from models.meta.ad_accounts import MetaAdAccount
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

# ------------------------------------------
# Enhanced Logging for LangGraph Nodes
# ------------------------------------------
def log_node_entry(node_name: str, state: dict = None):
    """Log entry into a LangGraph node"""
    logger.info(f"[NODE] ENTER: {node_name}")
    if state and logger.isEnabledFor(logging.DEBUG):
        # Log minimal state info for debugging
        logger.debug(f"[NODE] State keys: {list(state.keys()) if state else 'None'}")

def log_node_exit(node_name: str, success: bool = True, duration: float = 0.0):
    """Log exit from a LangGraph node"""
    status = "SUCCESS" if success else "FAILED"
    logger.info(f"[NODE] EXIT: {node_name} - {status} ({duration:.2f}s)")

# ------------------------------------------
# Enhanced Background Task Logging
# ------------------------------------------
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
    overall_start = time.perf_counter()
    logger.info("=" * 80)
    logger.info(f"🚀 [Background Task] STARTING Task {task_id} | Conversation {conversation_id} | User {user_id}")
    logger.info("=" * 80)

    try:
        initial_state = {}
        audit_report = None
        budget_plan = None
        db_messages = []

        # --------------------------------------------------------------------------
        # 1. SETUP SESSION (SHORT-LIVED)
        # --------------------------------------------------------------------------
        logger.info(f"[Background Task] Phase 1: Database Setup for Task {task_id}")
        setup_start = time.perf_counter()

        async with AsyncSessionLocal() as db:
            try:
                task = await agent_task_service.get_task_by_id_async(db, task_id, user_id)
                if not task:
                    logger.error(f"[Background Task] Task {task_id} not found in background runner.")
                    return

                old_status = task.status
                task.status = "PROCESSING"
                await db.commit()
                logger.info(f"[Background Task] Task {task_id} status: {old_status} → PROCESSING")

                # Retrieve Metadata needed for AI context
                logger.debug(f"[Background Task] Fetching audit report for conversation context")
                audit_report = await chat_service.get_last_audit_report(db, conversation_id)
                logger.debug(f"[Background Task] Fetching budget plan")
                budget_plan = await chat_service.get_last_budget_plan(db, conversation_id)
                db_messages = await chat_service.get_conversation_history_async(db, conversation_id)
                logger.info(f"[Background Task] Loaded {len(db_messages)} conversation messages")

                # Fetch Ad Account Details (Currency, Timezone)
                ad_account_id = payload_dict.get("ad_account_id")
                currency = None
                timezone = None
                if ad_account_id:
                    logger.debug(f"[Background Task] Fetching ad account details for {ad_account_id}")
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
                        logger.info(f"[Background Task] Found ad account {ad_account_id}: currency={currency}, tz={timezone}")

                # Construct initial state (ready for AI)
                persona_instructions = """
                You are 'Spot', an optimistic and world-class Digital Marketing Expert.
                TONE: Optimistic, Natural, Concise.
                CONTEXT: You are continuing a conversation.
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
                    "ad_account_id": ad_account_id,
                    "ad_account_currency": currency,
                    "ad_account_timezone": timezone,
                    "config": payload_dict.get("config", {}),
                    "meta_ads_data": payload_dict.get("meta_ads_data", []),
                    "ai_generated_report": audit_report,
                    "budget_proposal": budget_plan,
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

                logger.debug(f"[Background Task] Initial state prepared with keys: {list(initial_state.keys())}")

            except Exception as e:
                logger.error(f"[Background Task] Error during runner setup: {e}")
                logger.error(traceback.format_exc())
                await db.rollback()
                await agent_task_service.fail_task_async(db, task_id, f"Setup Error: {str(e)}")
                return
            finally:
                setup_duration = time.perf_counter() - setup_start
                logger.info(f"[Background Task] Setup phase completed in {setup_duration:.2f}s")

        # --------------------------------------------------------------------------
        # 2. AI EXECUTION (NO DB CONNECTION HELD)
        # --------------------------------------------------------------------------
        logger.info(f"[Background Task] Phase 2: AI Execution via LangGraph (Task {task_id})")
        ai_start = time.perf_counter()

        try:
            logger.info(f"[Background Task] Invoking master_graph.ainvoke for task {task_id}")
            result = await master_graph.ainvoke(
                initial_state,
                config={"configurable": {"thread_id": str(conversation_id)}}
            )
            ai_duration = time.perf_counter() - ai_start
            logger.info(f"[Background Task] AI execution completed in {ai_duration:.2f}s")
            logger.debug(f"[Background Task] AI result keys: {list(result.keys()) if result else 'None'}")

        except Exception as e:
            ai_duration = time.perf_counter() - ai_start
            logger.error(f"[Background Task] Error during AI execution after {ai_duration:.2f}s: {e}")
            logger.error(traceback.format_exc())
            async with AsyncSessionLocal() as db:
                await agent_task_service.fail_task_async(db, task_id, f"AI Error: {str(e)}")
            return

        # --------------------------------------------------------------------------
        # 3. COMPLETION SESSION (SHORT-LIVED)
        # --------------------------------------------------------------------------
        logger.info(f"[Background Task] Phase 3: Saving Results for Task {task_id}")
        completion_start = time.perf_counter()

        async with AsyncSessionLocal() as db:
            try:
                logger.debug(f"[Background Task] Creating SimpleUser helper")
                safe_user = SimpleUser(user_id)
                assistant_message = result["messages"][-1].content if result.get("messages") else ""
                logger.info(f"[Background Task] Assistant message length: {len(assistant_message)} chars")

                # A. Save Audit Report
                if result.get("ai_generated_report"):
                    logger.debug(f"[Background Task] Saving audit report to conversation")
                    await chat_service.add_message_to_conversation_async(
                        db, safe_user, conversation_id, role="assistant",
                        content=json.dumps({"type": "audit_report", "data": result["ai_generated_report"]})
                    )

                # B. Save Text Response
                logger.debug(f"[Background Task] Saving assistant response to conversation")
                await chat_service.add_message_to_conversation_async(
                    db, safe_user, conversation_id, role="assistant", content=assistant_message
                )

                # C. Mark Task as COMPLETED
                logger.debug(f"[Background Task] Updating task {task_id} to COMPLETED")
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
                    await db.commit()
                    logger.info(f"[Background Task] Task {task_id} marked as COMPLETED")
                else:
                    logger.warning(f"[Background Task] Task {task_id} not found during completion phase")

                logger.info(f"[Background Task] ✅ Task {task_id} Fully Completed")

            except Exception as e:
                logger.error(f"[Background Task] Error during runner completion: {e}")
                logger.error(traceback.format_exc())
                await db.rollback()
                # Double recovery if the completion session itself fails
                try:
                    await agent_task_service.fail_task_async(db, task_id, f"Completion Error: {str(e)}")
                except:
                    async with AsyncSessionLocal() as fresh_db:
                        await agent_task_service.fail_task_async(fresh_db, task_id, f"Completion Retry Error: {str(e)}")
            finally:
                completion_duration = time.perf_counter() - completion_start
                logger.info(f"[Background Task] Completion phase completed in {completion_duration:.2f}s")

    except Exception as e:
        logger.error(f"[Background Task] Unexpected error in run_background_integrated_flow: {e}")
        logger.error(traceback.format_exc())
        # Final attempt to mark task as failed
        try:
            async with AsyncSessionLocal() as db:
                await agent_task_service.fail_task_async(db, task_id, f"Unexpected Error: {str(e)}")
        except:
            logger.error(f"[Background Task] Failed to update task status after exception")
    finally:
        overall_duration = time.perf_counter() - overall_start
        logger.info("=" * 80)
        logger.info(f"🏁 [Background Task] FINISHED Task {task_id} | Total Duration: {overall_duration:.2f}s")
        logger.info("=" * 80)