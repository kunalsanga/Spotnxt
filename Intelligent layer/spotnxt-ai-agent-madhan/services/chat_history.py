# services/chat_history.py

"""Service layer for handling chat conversations and messages."""
import json
import logging
from typing import List, Optional, Union
from uuid import UUID 
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, desc 
from sqlalchemy.orm import Session

# Application-specific imports
from config import SUBSCRIPTION_MESSAGE_LIMITS
from models.chat_history import Conversation, ConversationMessage
from models.user import User

logger = logging.getLogger(__name__)

# --- FIX: Changed conversation_id type from UUID to int ---
async def get_or_create_conversation_async(db: AsyncSession, user: User, conversation_id: Optional[int] = None) -> Conversation:
    """
    Asynchronously retrieves an existing conversation or creates a new one for the user.
    """
    if conversation_id:
        # We try to find the conversation with the matching Integer ID
        result = await db.execute(
            select(Conversation).filter(
                Conversation.id == conversation_id,
                Conversation.user_id == user.id
            )
        )
        conversation = result.scalar_one_or_none()
        if conversation:
            return conversation
        else:
            logger.warning(f"Conversation ID {conversation_id} not found for user. Creating new one.")
    
    # Create new conversation if ID not provided or not found
    new_conversation = Conversation(user_id=user.id, title="New Chat")
    db.add(new_conversation)
    await db.commit()
    await db.refresh(new_conversation)
    return new_conversation


async def add_message_to_conversation_async(
    db: AsyncSession, 
    user: User,
    conversation_id: Union[int, Conversation],
    role: str, 
    content: str
):
    """
    Asynchronously adds a new message to a conversation.
    """
    if isinstance(conversation_id, Conversation):
        conversation = conversation_id
        conv_id = conversation.id
    else:
        conv_id = conversation_id
        conversation = await get_or_create_conversation_async(db, user, conv_id)
    
    # Use 'starter' as a default if the plan is not set.
    user_plan = getattr(user, 'subscription_plan_id', 'starter') or "starter"
    
    # Look up the message limit for the user's plan from config
    limit = SUBSCRIPTION_MESSAGE_LIMITS.get(user_plan, 10) 
    NON_COUNTED_ROLES = {"system_summary", "assistant_fast"}
    if role not in NON_COUNTED_ROLES and limit != -1:
        current_count = await count_messages_in_conversation_async(db, conv_id)
        if current_count >= limit:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Message limit for your plan has been reached."
            )

    new_message = ConversationMessage(
        conversation_id=conv_id,
        role=role,
        content=content
    )
    db.add(new_message)
    
    # Update conversation title on first user message
    if conversation and conversation.title == "New Chat" and role == "user":
        try:
            short_title = " ".join(content.split()[:4])
            conversation.title = (short_title[:30] + '...') if len(short_title) > 30 else short_title
        except Exception as e:
            logger.warning(f"Failed to update conversation title: {e}")

    await db.flush()
    return new_message
    return new_message


async def count_messages_in_conversation_async(db: AsyncSession,conversation_id: int) -> int:
        result = await db.execute(
            select(func.count(ConversationMessage.id))
            .where(ConversationMessage.conversation_id == conversation_id)
            .where(ConversationMessage.role == "user")  # 🔥 FIX
        )
        return result.scalar()


async def get_conversation_history_async(db: AsyncSession, conversation_id: int) -> List[ConversationMessage]: # --- FIX: Changed to int ---
    """
    Asynchronously retrieves all messages for a given conversation.
    """
    stmt = (
        select(ConversationMessage)
        .where(ConversationMessage.conversation_id == conversation_id)
        .order_by(ConversationMessage.created_at.asc())
    )
    result = await db.execute(stmt)
    return result.scalars().all()
# --- NEW: Fetch last audit report from conversation history ---



async def get_last_audit_report(db: AsyncSession, conversation_id: int):
    stmt = (
        select(ConversationMessage)
        .where(
            ConversationMessage.conversation_id == conversation_id,
            ConversationMessage.role == "assistant",
            ConversationMessage.content.like('{"type": "audit_report"%')
        )
        .order_by(ConversationMessage.created_at.desc())
        .limit(1)
    )

    result = await db.execute(stmt)
    msg = result.scalar_one_or_none()

    if not msg:
        return None

    try:
        payload = json.loads(msg.content)
        return payload.get("data")
    except Exception:
        return None



async def get_last_budget_plan(db: AsyncSession, conversation_id: int):
    """
    Fetch the most recent budget optimization plan from conversation history.
    """
    stmt = (
        select(ConversationMessage)
        .where(
            ConversationMessage.conversation_id == conversation_id,
            ConversationMessage.role == "assistant",
            ConversationMessage.content.like('{"type": "budget_plan"%')
        )
        .order_by(ConversationMessage.created_at.desc())
        .limit(1)
    )

    result = await db.execute(stmt)
    msg = result.scalar_one_or_none()

    if not msg:
        return None

    try:
        payload = json.loads(msg.content)
        return payload.get("data")
    except Exception:
        return None
async def delete_messages_async(
    db: AsyncSession,
    conversation_id: int,
    message_ids: list[int]
):
    """
    Delete messages by ID after they are summarized.
    """
    if not message_ids:
        return

    stmt = (
        select(ConversationMessage)
        .where(ConversationMessage.id.in_(message_ids))
        .where(ConversationMessage.conversation_id == conversation_id)
    )

    result = await db.execute(stmt)
    messages = result.scalars().all()

    for msg in messages:
        await db.delete(msg)

    await db.commit()
