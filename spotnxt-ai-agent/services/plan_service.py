import logging
from typing import Dict, Any
from sqlalchemy.orm import Session
from fastapi import HTTPException, status

from models.user import User
from models.credits import CreditTransaction, CreditTransactionType
from models.subscription import PlanTier

logger = logging.getLogger(__name__)

# --- CREDIT COST MAPPING ---
# Define strict credit costs for actions to prevent abuse
CREDIT_COSTS = {
    "chat_query": 1,
    "upload_analysis": 5,
    "campaign_generation": 20,
    "image_generation_standard": 10,     # Gemini
    "image_generation_premium": 25,      # DALL-E / Flux standard
    "image_generation_cinematic": 50,    # HD cinematic renders
    "starter_audit": 10,                 # Basic audit for starter users
    "full_audit": 100,
    "veo_video_render": 250,             # Base cost for short video
}

def get_user_capabilities(user: User) -> Dict[str, Any]:
    """
    Returns the routing strategy and capabilities based on the user's active tier and currency.
    """
    if not user.subscription_active or not user.plan:
        return _get_india_capabilities(PlanTier.STARTER)

    tier = user.plan.tier
    currency = getattr(user.plan, 'currency', 'INR')

    if currency == 'USD':
        return _get_international_capabilities(tier)
    else:
        return _get_india_capabilities(tier)

def _get_india_capabilities(tier: PlanTier) -> Dict[str, Any]:
    if tier == PlanTier.GROWTH:
        return {
            "tier": "GROWTH",
            "model_text_primary": "gpt-5.5",
            "model_text_fallback": "gpt-5.4-nano",
            "model_vision": "gpt-5-mini",
            "model_image": ["gpt-image-2", "FLUX.2-pro"],
            "video_enabled": True,
            "campaign_intelligence": "advanced",
            "audit_depth": "full",
            "rendering_speed": "priority",
            "multi_stage_pipelines": True,
            "limits": {
                "max_concurrent_renders": 3,
                "max_audit_items": 50,
                "max_upload_size_mb": 50,
                "max_images_per_campaign": 20,
                "max_video_duration_sec": 15
            }
        }
    elif tier == PlanTier.ENTERPRISE:
        return {
            "tier": "SCALE PRO",
            "model_text_primary": "us.anthropic.claude-sonnet-4-6",
            "model_text_fallback": "gpt-5.4-nano",
            "model_vision": "gpt-5-mini",
            "model_image": ["gpt-image-2", "FLUX.2-pro", "Imagen 4 Ultra"],
            "video_enabled": True,
            "campaign_intelligence": "predictive",
            "audit_depth": "enterprise",
            "rendering_speed": "highest",
            "multi_stage_pipelines": True,
            "limits": {
                "max_concurrent_renders": 10,
                "max_audit_items": 500,
                "max_upload_size_mb": 500,
                "max_images_per_campaign": 100,
                "max_video_duration_sec": 60
            }
        }
    
    # Default to STARTER for India
    return {
        "tier": "STARTER",
        "model_text_primary": "gpt-5-mini",
        "model_text_fallback": "gpt-5.4-nano",
        "model_vision": "gpt-5-mini",
        "model_image": ["gemini-3.1-flash-image-preview", "gpt-image-2"],
        "video_enabled": False,
        "campaign_intelligence": "standard",
        "audit_depth": "limited",
        "rendering_speed": "normal",
        "multi_stage_pipelines": False,
        "limits": {
            "max_concurrent_renders": 1,
            "max_audit_items": 10,
            "max_upload_size_mb": 10,
            "max_images_per_campaign": 5,
            "max_video_duration_sec": 0
        }
    }


def _get_international_capabilities(tier: PlanTier) -> Dict[str, Any]:
    if tier == PlanTier.GROWTH:
        return {
            "tier": "GROWTH",
            "model_text_primary": "us.anthropic.claude-sonnet-4-6",
            "model_text_fallback": "gpt-5.4-nano",
            "model_vision": "gpt-5-mini",
            "model_image": ["gpt-image-2", "FLUX.2-pro"],
            "video_enabled": True,
            "campaign_intelligence": "advanced",
            "audit_depth": "full",
            "rendering_speed": "priority",
            "multi_stage_pipelines": True,
            "limits": {
                "max_concurrent_renders": 3,
                "max_audit_items": 50,
                "max_upload_size_mb": 50,
                "max_images_per_campaign": 20,
                "max_video_duration_sec": 15
            }
        }
    elif tier == PlanTier.ENTERPRISE:
        return {
            "tier": "SCALE PRO",
            "model_text_primary": "us.anthropic.claude-sonnet-4-6",
            "model_text_fallback": "gpt-5.4-nano",
            "model_vision": "gpt-5-mini",
            "model_image": ["gpt-image-2", "FLUX.2-pro", "Imagen 4 Ultra"],
            "video_enabled": True,
            "campaign_intelligence": "predictive",
            "audit_depth": "enterprise",
            "rendering_speed": "highest",
            "multi_stage_pipelines": True,
            "limits": {
                "max_concurrent_renders": 10,
                "max_audit_items": 500,
                "max_upload_size_mb": 500,
                "max_images_per_campaign": 100,
                "max_video_duration_sec": 60
            }
        }
    
    # Default to STARTER for International
    return {
        "tier": "STARTER",
        "model_text_primary": "gpt-5.5",
        "model_text_fallback": "gpt-5.4-nano",
        "model_vision": "gpt-5-mini",
        "model_image": ["gemini-3.1-flash-image-preview", "gpt-image-2"],
        "video_enabled": False,
        "campaign_intelligence": "standard",
        "audit_depth": "limited",
        "rendering_speed": "normal",
        "multi_stage_pipelines": False,
        "limits": {
            "max_concurrent_renders": 1,
            "max_audit_items": 10,
            "max_upload_size_mb": 10,
            "max_images_per_campaign": 5,
            "max_video_duration_sec": 0
        }
    }

from models.usage import UsageLog
from sqlalchemy.sql import func
import time

def reserve_credits(db: Session, user: User, workflow: str, custom_amount: int = None) -> UsageLog:
    """
    Step 1: Reserve credits for a workflow.
    Checks balance, deducts, and creates a PENDING UsageLog.
    """
    cost = custom_amount if custom_amount is not None else CREDIT_COSTS.get(workflow, 0)
    
    if cost > 0 and user.credits < cost:
        logger.warning(f"[METERING] User {user.id} tried '{workflow}' (cost={cost}) but only has {user.credits} credits.")
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=f"Insufficient credits. This workflow requires {cost} credits, but you have {user.credits}."
        )
        
    if cost > 0:
        user.credits -= cost
    
    log_entry = UsageLog(
        user_id=user.id,
        workflow=workflow,
        reserved_credits=cost,
        status="PENDING"
    )
    db.add(log_entry)
    db.commit()
    db.refresh(log_entry)
    
    logger.info(f"[METERING] Reserved {cost} credits for User {user.id} (Workflow: '{workflow}', Log ID: {log_entry.id})")
    return log_entry

def commit_credits(db: Session, log_id: int, final_cost: int = None, tokens: int = 0, model: str = None, execution_time: float = None):
    """
    Step 2a: Commit the workflow.
    Marks UsageLog as COMPLETED, records stats, and refunds any unused reserved credits.
    """
    log_entry = db.query(UsageLog).filter(UsageLog.id == log_id).first()
    if not log_entry or log_entry.status != "PENDING":
        return
        
    if final_cost is None:
        final_cost = log_entry.reserved_credits
        
    # Refund difference if final cost is less than reserved
    refund_amount = log_entry.reserved_credits - final_cost
    if refund_amount > 0:
        user = db.query(User).filter(User.id == log_entry.user_id).first()
        if user:
            user.credits += refund_amount
            logger.info(f"[METERING] Refunded {refund_amount} unused credits to User {user.id} for Log {log_id}")
            
    # Write the actual credit transaction ledger entry
    if final_cost > 0:
        txn = CreditTransaction(
            user_id=log_entry.user_id,
            amount=-final_cost,
            transaction_type=CreditTransactionType.TASK_DEBIT,
            description=f"Workflow: {log_entry.workflow}"
        )
        db.add(txn)
        
    log_entry.status = "COMPLETED"
    log_entry.credits_charged = final_cost
    log_entry.tokens = tokens
    log_entry.model_used = model
    log_entry.execution_time_sec = execution_time
    log_entry.completed_at = func.now()
    
    db.commit()

def refund_credits(db: Session, log_id: int, error_message: str = None):
    """
    Step 2b: Fail and Refund.
    If a workflow crashes, this fully refunds the reserved credits and marks as FAILED.
    """
    log_entry = db.query(UsageLog).filter(UsageLog.id == log_id).first()
    if not log_entry or log_entry.status != "PENDING":
        return
        
    if log_entry.reserved_credits > 0:
        user = db.query(User).filter(User.id == log_entry.user_id).first()
        if user:
            user.credits += log_entry.reserved_credits
            logger.info(f"[METERING] Refunded {log_entry.reserved_credits} credits to User {user.id} due to FAILED Log {log_id}")
            
    log_entry.status = "FAILED"
    log_entry.error_message = error_message
    log_entry.completed_at = func.now()
    db.commit()

def check_and_deduct_credits(db: Session, user: User, action: str, custom_amount: int = None) -> bool:
    """
    Legacy wrapper for instant deduction (Chat, Uploads).
    It immediately reserves and commits.
    """
    try:
        log_entry = reserve_credits(db, user, action, custom_amount)
        commit_credits(db, log_entry.id)
        return True
    except HTTPException:
        raise

# --- ASYNC COUNTERPARTS ---
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

async def reserve_credits_async(db: AsyncSession, user_id: int, workflow: str, custom_amount: int = None) -> UsageLog:
    """Async wrapper: Reserves credits and creates a PENDING UsageLog."""
    cost = custom_amount if custom_amount is not None else CREDIT_COSTS.get(workflow, 0)
    
    # Get user
    result = await db.execute(select(User).filter(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
        
    if cost > 0 and user.credits < cost:
        logger.warning(f"[METERING] User {user.id} tried '{workflow}' (cost={cost}) but only has {user.credits} credits.")
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=f"Insufficient credits. This workflow requires {cost} credits, but you have {user.credits}."
        )
        
    if cost > 0:
        user.credits -= cost
    
    log_entry = UsageLog(
        user_id=user.id,
        workflow=workflow,
        reserved_credits=cost,
        status="PENDING"
    )
    db.add(log_entry)
    await db.commit()
    await db.refresh(log_entry)
    
    logger.info(f"[METERING] (Async) Reserved {cost} credits for User {user.id} (Workflow: '{workflow}', Log ID: {log_entry.id})")
    return log_entry

async def commit_credits_async(db: AsyncSession, log_id: int, final_cost: int = None, tokens: int = 0, model: str = None, execution_time: float = None):
    """Async wrapper: Commits the workflow and refunds any unused reserved credits."""
    result = await db.execute(select(UsageLog).filter(UsageLog.id == log_id))
    log_entry = result.scalar_one_or_none()
    
    if not log_entry or log_entry.status != "PENDING":
        return
        
    if final_cost is None:
        final_cost = log_entry.reserved_credits
        
    # Refund difference if final cost is less than reserved
    refund_amount = log_entry.reserved_credits - final_cost
    if refund_amount > 0:
        u_result = await db.execute(select(User).filter(User.id == log_entry.user_id))
        user = u_result.scalar_one_or_none()
        if user:
            user.credits += refund_amount
            logger.info(f"[METERING] (Async) Refunded {refund_amount} unused credits to User {user.id} for Log {log_id}")
            
    # Write the actual credit transaction ledger entry
    if final_cost > 0:
        txn = CreditTransaction(
            user_id=log_entry.user_id,
            amount=-final_cost,
            transaction_type=CreditTransactionType.TASK_DEBIT,
            description=f"Workflow: {log_entry.workflow}"
        )
        db.add(txn)
        
    log_entry.status = "COMPLETED"
    log_entry.credits_charged = final_cost
    log_entry.tokens = tokens
    log_entry.model_used = model
    log_entry.execution_time_sec = execution_time
    log_entry.completed_at = func.now()
    
    await db.commit()

async def refund_credits_async(db: AsyncSession, log_id: int, error_message: str = None):
    """Async wrapper: Fails the log and refunds all reserved credits."""
    result = await db.execute(select(UsageLog).filter(UsageLog.id == log_id))
    log_entry = result.scalar_one_or_none()
    
    if not log_entry or log_entry.status != "PENDING":
        return
        
    if log_entry.reserved_credits > 0:
        u_result = await db.execute(select(User).filter(User.id == log_entry.user_id))
        user = u_result.scalar_one_or_none()
        if user:
            user.credits += log_entry.reserved_credits
            logger.info(f"[METERING] (Async) Refunded {log_entry.reserved_credits} credits to User {user.id} due to FAILED Log {log_id}")
            
    log_entry.status = "FAILED"
    log_entry.error_message = error_message
    log_entry.completed_at = func.now()
    await db.commit()

