# services/agent/agent_task_utils.py
import logging
from uuid import UUID
from typing import Optional, Any, Dict, Union
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from models.agent_task import AgentTask
from schemas.meta.audit_report import AiAuditReport 

logger = logging.getLogger(__name__)

async def get_task_by_id_async(db: AsyncSession, task_id: UUID, user_id: Optional[int] = None) -> Optional[AgentTask]:
    """
    Fetches a single agent task by its ID, optionally verifying user ownership.
    """
    stmt = select(AgentTask).where(AgentTask.id == task_id)
    if user_id:
        stmt = stmt.where(AgentTask.user_id == user_id)
    
    result = await db.execute(stmt)
    task = result.scalar_one_or_none()
    
    if not task:
        logger.warning(f"Task {task_id} not found for user {user_id or 'any'}.")
        
    return task

async def save_task_report(
    db: AsyncSession,
    task_id: UUID,
    report_model: Union[AiAuditReport, Dict[str, Any], None], # Updated Type Hint
    new_status: str = "COMPLETED",
    error_message: Optional[str] = None
):
    """
    Updates an AgentTask with its final report.
    Robustly handles both Pydantic models and plain Dictionaries.
    """
    task = await get_task_by_id_async(db, task_id)
    if not task:
        logger.error(f"Task {task_id} not found during report saving.")
        return None

    report_json = None
    
    if report_model:
        try:
            # --- FIX: Check type before dumping ---
            if hasattr(report_model, "model_dump"):
                # It's a Pydantic V2 model
                report_json = report_model.model_dump()
            elif hasattr(report_model, "dict"):
                 # It's a Pydantic V1 model
                report_json = report_model.dict()
            elif isinstance(report_model, dict):
                # It's already a dictionary
                report_json = report_model
            else:
                # Fallback: try to cast to dict
                report_json = dict(report_model)
            # --------------------------------------

        except Exception as e:
            logger.error(f"Failed to serialize final report for task {task_id}: {e}")
            report_json = {
                "error": "Failed to serialize final report",
                "details": str(e)
            }
            new_status = "FAILED"
            
    elif error_message:
        # Save a simple error or clarification question
        if new_status == "AWAITING_CLARIFICATION":
             report_json = {"clarification_question": error_message}
        else:
             report_json = {"error": error_message}
        
    else:
        # Default success message
        report_json = {"message": "Task completed successfully."}

    # Update the task record
    task.final_report = report_json
    task.status = new_status
    
    try:
        db.add(task)
        await db.commit()
        await db.refresh(task)
        logger.info(f"Task {task_id} successfully updated with final report. Status: {new_status}")
        return task
    except Exception as e:
        logger.error(f"Failed to commit final report for task {task_id}: {e}")
        await db.rollback()
        return None