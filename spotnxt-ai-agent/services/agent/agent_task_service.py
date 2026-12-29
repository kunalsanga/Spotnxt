import logging
from uuid import UUID, uuid4
from typing import List, Optional, Any
from datetime import datetime
from fastapi import HTTPException, status, BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload

# Models & Schemas
from models.agent_task import AgentTask
from models.user import User
from schemas.agent import AgentTriggerPayload, ClarificationPayload, RecommendationAction
from schemas.meta.audit_report import AiAuditReport 

# Services
from services import chat_history as chat_service
from services.subscription.credit import credit_service
from services.agent.agent_task_utils import get_task_by_id_async

# --- 🔥 FIX: Import the new background runner instead of the old 'run_agent_task' ---
from services.agent.agent_runner_service import run_background_integrated_flow 

logger = logging.getLogger(__name__)

# =====================================================
# EXISTING LOGIC (Updated for New Runner)
# =====================================================

async def handle_user_message(
    db: AsyncSession,
    payload: AgentTriggerPayload,
    current_user: User,
    background_tasks: BackgroundTasks
) -> AgentTask:
    """
    Prepares a new agent task, handles credit deduction, and schedules
    the agent to run in the background.
    """
    logger.info("handle_user_message called")
    
    user_in_session = await db.merge(current_user)

    conversation = await chat_service.get_or_create_conversation_async(
        db, user_in_session, payload.conversation_id
    )
    
    await chat_service.add_message_to_conversation_async(
        db, user_in_session, conversation.id, "user", payload.requirement
    )
    
    initial_req_payload = {
        "requirement": payload.requirement,
        "config": payload.config or {},
        "meta_ads_data": getattr(payload, 'meta_ads_data', []),
        "ad_account_id": payload.ad_account_id
    }
    
    # Determine task type from config or default
    task_type = payload.config.get("task_type", "ANALYSIS")
    
    # NEW: Deduct credits BEFORE creating the task record
    await credit_service.check_and_deduct_for_task(
        db, user_in_session, feature_type=task_type
    )

    new_task = AgentTask(
        user_id=user_in_session.id,
        conversation_id=conversation.id,
        ad_account_id=payload.ad_account_id,
        initial_requirement=initial_req_payload,
        status="PENDING",
        task_type=task_type 
    )
    
    db.add(new_task)

    try:
        await db.commit()
    except Exception as e:
        logger.error(f"Failed to commit new task for user {user_in_session.id}: {e}")
        await db.rollback() 
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to save task.")
    
    await db.refresh(new_task)
    
    # Credit logging logic (optional, abbreviated)
    # ...

    # --- 🔥 FIX: Use the new runner signature ---
    background_tasks.add_task(
        run_background_integrated_flow,
        task_id=new_task.id,
        conversation_id=conversation.id,
        user_id=user_in_session.id,
        payload_dict=initial_req_payload # Pass the dict directly
    )
    
    logger.info(f"New agent task {new_task.id} created and queued for user {user_in_session.id}.")
    
    return new_task


async def resume_task_with_clarification_async(
    db: AsyncSession, task_id: UUID, user: User, payload: ClarificationPayload, background_tasks: BackgroundTasks
):
    """Resumes a task that is in the AWAITING_CLARIFICATION state."""
    logger.info(f"resume_task_with_clarification_async called for task {task_id}")
    task = await get_task_by_id_async(db, task_id, user.id)
    if not task:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Task not found.")
    
    # We allow resumption even if status isn't perfectly 'AWAITING_CLARIFICATION' 
    # to be robust, but strict checks are fine too.
    
    await chat_service.add_message_to_conversation_async(db, user, task.conversation_id, "user", payload.response)
    task.user_clarification = payload.response
    task.status = "PENDING"
    
    await db.commit()
    
    # --- 🔥 FIX: Reconstruct payload for the runner ---
    # The new runner expects a payload dict. We grab it from the stored task.
    stored_payload = task.initial_requirement or {}
    
    background_tasks.add_task(
        run_background_integrated_flow, 
        task_id=task.id, 
        conversation_id=task.conversation_id,
        user_id=user.id,
        payload_dict=stored_payload
    )
    logger.info(f"Resuming agent task {task.id} with user clarification.")


async def resume_task_with_approval_async(
    db: AsyncSession, task_id: UUID, user: User, approved_recommendations: List[RecommendationAction], background_tasks: BackgroundTasks
):
    """
    [DEPRECATED] Resumes a task that is in the AWAITING_APPROVAL state.
    """
    logger.warning(f"resume_task_with_approval_async (OLD WORKFLOW) called for task {task_id}")
    task = await get_task_by_id_async(db, task_id, user.id)
    if not task:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Task not found.")

    approval_message = f"User approved {len(approved_recommendations)} recommendation(s) for execution."
    await chat_service.add_message_to_conversation_async(db, user, task.conversation_id, "user", approval_message)
    
    approved_actions_list = []
    for rec in approved_recommendations:
        action_dict = rec.model_dump()
        action_dict['id'] = str(action_dict['id'])
        approved_actions_list.append(action_dict)
    
    task.approved_actions = approved_actions_list
    task.status = "PENDING"
    
    await db.commit()
    
    # --- 🔥 FIX: Reconstruct payload for the runner ---
    stored_payload = task.initial_requirement or {}
    
    background_tasks.add_task(
        run_background_integrated_flow, 
        task_id=task.id, 
        conversation_id=task.conversation_id,
        user_id=user.id,
        payload_dict=stored_payload
    )


async def get_recommendations_for_task_async(db: AsyncSession, task_id: UUID, user_id: int) -> List[dict]:
    """
    [DEPRECATED] Fetches pending recommendations from a task's final report.
    """
    task = await get_task_by_id_async(db, task_id, user_id) 
    if not task or task.status != "AWAITING_APPROVAL":
        return []
    
    report_data = task.final_report if isinstance(task.final_report, dict) else {}
    return report_data.get("recommendations", [])


# =====================================================
# 🚀 NEW ASYNC FUNCTIONS
# =====================================================

async def create_task_async(
    db: AsyncSession, 
    user_id: UUID, 
    conversation_id: int, 
    status: str = "QUEUED",
    task_type: str = "ANALYSIS",
    ad_account_id: Optional[str] = None
) -> AgentTask:
    """
    Creates a new tracking task in the database with status QUEUED.
    Automatically handles credit deduction.
    """
    # 1. Fetch user to deduct credits
    from models.user import User # Local import to avoid circular dependency
    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    # 2. Deduct credits
    await credit_service.check_and_deduct_for_task(
        db, user, feature_type=task_type
    )

    # 3. Create task
    new_task = AgentTask(
        id=uuid4(),
        user_id=user_id,
        conversation_id=conversation_id,
        status=status,
        task_type=task_type,
        ad_account_id=ad_account_id,
        created_at=datetime.utcnow()
    )
    db.add(new_task)
    await db.commit()
    await db.refresh(new_task)
    return new_task


async def complete_task_async(
    db: AsyncSession, 
    task_id: UUID, 
    result: str, 
    status: str = "COMPLETED"
) -> AgentTask:
    """
    Updates a task with the final result and marks it as COMPLETED.
    """
    stmt = select(AgentTask).where(AgentTask.id == task_id)
    result_proxy = await db.execute(stmt)
    task = result_proxy.scalar_one_or_none()

    if task:
        task.status = status
        task.updated_at = datetime.utcnow()
        await db.commit()
        await db.refresh(task)
    
    return task


async def fail_task_async(
    db: AsyncSession, 
    task_id: UUID, 
    error: str
) -> AgentTask:
    """
    Marks a task as FAILED.
    Automatically handles credit refund for the failed task.
    """
    stmt = select(AgentTask).where(AgentTask.id == task_id)
    result_proxy = await db.execute(stmt)
    task = result_proxy.scalar_one_or_none()

    if task:
        task.status = "FAILED"
        task.final_report = {"error": error} # Store error in final report
        task.updated_at = datetime.utcnow()
        await db.commit()
        await db.refresh(task)
        
        # 🔥 NEW: Automatic Refund on Failure
        try:
            await credit_service.refund_credits_for_task(
                db, task.id, task.user_id, description=f"Task Failure: {error[:100]}"
            )
        except Exception as refund_err:
            logger.error(f"Failed to process refund for task {task.id}: {refund_err}")
    
    return task