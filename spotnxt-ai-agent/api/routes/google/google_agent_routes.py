# api/routes/google/google_agent_routes.py
"""
Google Ads AI Agent Chat Endpoint.

POST /api/google/agent/chat — Send a message to the AI agent about Google Ads.

Uses the same supervisor brain but passes platform="google" in the state
so the agent routes to Google-specific tools and data sources.
"""

import logging
import json
import asyncio
from uuid import UUID
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel

from db.session import get_async_db, AsyncSessionLocal
from models.user import User
from services.auth import get_current_user
from dependancies.trial_check import verify_trial_active

# Services
from services import chat_history as chat_service
from services.agent import agent_task_service
from services.agent.agent_runner_service import run_background_integrated_flow

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/google/agent", tags=["Google Ads Agent"])


class GoogleAgentPayload(BaseModel):
    """Payload for Google Ads agent chat messages."""
    requirement: str
    ad_account_id: str                     # Google Ads customer ID
    conversation_id: Optional[int] = None
    mode: Optional[str] = None             # "normal_audit", "deep_audit", etc.


@router.post("/chat")
async def google_agent_chat(
    payload: GoogleAgentPayload,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_async_db),
    current_user: User = Depends(verify_trial_active),
):
    """
    Send a message to the AI agent specifically about Google Ads.
    
    This endpoint works exactly like the Meta agent endpoint but:
    1. Sets platform="google" in the agent state
    2. Routes to Google-specific audit/analysis tools
    3. Uses Google Ads data instead of Meta Ads data
    """
    # 1. Handle Conversation
    conversation = await chat_service.get_or_create_conversation_async(
        db, current_user, payload.conversation_id
    )

    # 2. Fast greetings
    fast_messages = {"hi", "hello", "hey", "test"}
    if payload.requirement.strip().lower() in fast_messages:
        reply = "Hello! 👋 I'm ready to help with your Google Ads. What would you like to know?"
        await chat_service.add_message_to_conversation_async(
            db, current_user, conversation.id, "user", payload.requirement
        )
        await chat_service.add_message_to_conversation_async(
            db, current_user, conversation.id, "assistant", reply
        )
        fake_task = await agent_task_service.create_task_async(
            db, current_user.id, conversation.id, status="COMPLETED"
        )
        return {
            "task_id": fake_task.id,
            "conversation_id": conversation.id,
            "status": "COMPLETED",
            "message": reply,
            "platform": "google",
        }

    # 3. Save user message
    await chat_service.add_message_to_conversation_async(
        db, current_user, conversation.id, role="user", content=payload.requirement
    )

    # 4. Create tracking task
    new_task = await agent_task_service.create_task_async(
        db,
        user_id=current_user.id,
        conversation_id=conversation.id,
        status="QUEUED",
    )

    # 5. Build payload with Google-specific fields
    payload_dict = payload.model_dump()
    payload_dict["platform"] = "google"  # Key differentiator

    # 6. Offload to background
    background_tasks.add_task(
        run_background_integrated_flow,
        task_id=new_task.id,
        conversation_id=conversation.id,
        user_id=current_user.id,
        payload_dict=payload_dict,
    )

    return {
        "task_id": new_task.id,
        "conversation_id": conversation.id,
        "status": "QUEUED",
        "platform": "google",
        "message": "Google Ads agent started. Connect to SSE stream for updates.",
    }
