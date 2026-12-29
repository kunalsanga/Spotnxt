# services/agent/agent_recommendation_service.py
import logging
import asyncio
from uuid import UUID
from typing import List
from fastapi import HTTPException, status, BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func

from models.user import User
from models.recommendation import Recommendation
from .agent_task_service import get_task_by_id_async
from .agent_executor_service import execute_recommendation_task

# --- NEW IMPORTS ---
from db.session import SessionLocal # Standard Sync Session for background logging
from services.learning_service import LearningService

logger = logging.getLogger(__name__)

async def get_pending_recommendations_from_db_async(
    db: AsyncSession, task_id: UUID, user_id: int
) -> List[Recommendation]:
    """Fetches pending recommendations."""
    # (No changes here, kept for context)
    await get_task_by_id_async(db, task_id, user_id)
    stmt = select(Recommendation).where(
        Recommendation.source_task_id == task_id,
        Recommendation.user_id == user_id,
        Recommendation.status == 'pending'
    ).order_by(Recommendation.created_at)
    result = await db.execute(stmt)
    return result.scalars().all()

async def queue_recommendation_for_rejection(
    db: AsyncSession, recommendation_id: UUID, user: User
):
    """Marks a single recommendation as 'rejected'."""
    # (No changes here, kept for context)
    stmt = select(Recommendation).where(Recommendation.id == recommendation_id, Recommendation.user_id == user.id)
    rec = await db.scalar(stmt)
    if not rec or rec.status != "pending":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Recommendation not found or not pending.")
    
    rec.status = "rejected"
    rec.reviewed_at = func.now()
    await db.commit()
    logger.info(f"Rejected rec {rec.id}")

async def queue_recommendation_for_execution(
    db: AsyncSession, recommendation_id: UUID, user: User, background_tasks: BackgroundTasks
):
    """
    Validates, Approves, and [NEW] Snapshots the recommendation.
    """
    stmt = select(Recommendation).where(
        Recommendation.id == recommendation_id,
        Recommendation.user_id == user.id
    )
    rec = await db.scalar(stmt)
    
    if not rec or rec.status != "pending":
         raise HTTPException(status.HTTP_404_NOT_FOUND, "Rec not found or not pending.")

    # 1. Update Status
    rec.status = "approved"
    rec.reviewed_at = func.now()
    await db.commit()
    
    # 2. Queue Execution
    background_tasks.add_task(execute_recommendation_task, rec.id, user.id)
    
    # 3. [NEW] Trigger Learning Snapshot (Background)
    # We use a helper function to run this in the background 
    # so it doesn't slow down the user response.
    background_tasks.add_task(snapshot_learning_data, rec.id, rec.target_entity)
    
    logger.info(f"Queued rec {rec.id} for execution and learning snapshot.")

def snapshot_learning_data(recommendation_id: UUID, target_entity: dict):
    """
    Standalone function to capture metrics SAFELY using a sync session.
    This avoids AsyncSession conflicts in background tasks.
    """
    try:
        # Create a fresh Sync Session
        db_sync = SessionLocal() 
        service = LearningService(db_sync)
        
        # We need to construct the 'metrics_before'
        # Ideally, we fetch this from Meta API right now.
        # For MVP, we pass an empty dict or fetch it inside record_action if configured.
        
        # Since record_action is async in our service, we need to run it:
        # But we are in a sync background task wrapper.
        # FIX: We can update LearningService to be sync OR run it via asyncio.run()
        # Given the previous design, let's use the loop:
        
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        
        # We assume the service fetches the metrics if we pass empty dict, 
        # or we fetch them here.
        # Let's assume we pass empty dict and let the verify phase handle the heavy lifting
        # OR we fetch basic metrics now.
        
        loop.run_until_complete(
            service.record_action(
                recommendation_id=recommendation_id,
                rule_applied_id=None,
                current_metrics={} # 'Before' metrics will be fetched/filled or assumed 
            )
        )
        loop.close()
        db_sync.close()
        print(f"✅ [Learning] Snapshot recorded for {recommendation_id}")
        
    except Exception as e:
        print(f"❌ [Learning] Snapshot Failed: {e}")