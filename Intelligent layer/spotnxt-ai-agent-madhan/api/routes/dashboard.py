from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session # <-- 1. Use sync Session
from typing import List, Optional
import uuid

from db.session import get_db # <-- 2. Use sync get_db
from models.user import User
from models.agent_task import AgentTask
# --- 3. THIS IS THE FIX ---
from api.routes.auth import get_current_user # <-- Correct import path and function
# --- END FIX ---
from schemas.dashboard import DashboardTaskItem, DashboardTaskDetail 
from sqlalchemy import select
from sqlalchemy.orm import selectinload

router = APIRouter()

@router.get(
    "/dashboard/activity",
    response_model=List[DashboardTaskItem],
    summary="Get User Activity Feed"
)
async def get_user_activity(
    db: Session = Depends(get_db), # <-- 4. Use sync db dependency
    current_user: User = Depends(get_current_user), # <-- 5. Use correct auth dependency
    limit: int = 20
):
    """
    Fetches the most recent agent tasks for the logged-in user.
    This powers the main dashboard activity list.
    """
    # Use sync db.query()
    tasks = (
        db.query(AgentTask)
        .filter(AgentTask.user_id == current_user.id)
        .order_by(AgentTask.created_at.desc())
        .limit(limit)
        .all()
    )
    
    return [DashboardTaskItem.from_orm_with_summary(task) for task in tasks]


@router.get(
    "/dashboard/tasks/{task_id}",
    response_model=DashboardTaskDetail,
    summary="Get Specific Task Details"
)
async def get_task_details(
    task_id: uuid.UUID,
    db: Session = Depends(get_db), # <-- 6. Use sync db dependency
    current_user: User = Depends(get_current_user), # <-- 7. Use correct auth dependency
):
    """
    Fetches the full details for a single agent task, including the
    complete final_report JSON.
    """
    # Use sync db.query()
    task = (
        db.query(AgentTask)
        .filter(AgentTask.id == task_id, AgentTask.user_id == current_user.id)
        .first()
    )
    
    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
        
    return task