from sqlalchemy import Column, Integer, String, Text, ForeignKey, TIMESTAMP, Boolean
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from db.base import Base


class Conversation(Base):
    """Represents a single conversation thread between a user and the agent."""
    __tablename__ = "conversations"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    title = Column(String, default="New Conversation")
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())

     # 🔐 POLICY / CONSENT STATE (ADD THESE)
    awaiting_consent = Column(Boolean, default=False)
    user_consent = Column(Boolean, nullable=True)

    policy_status = Column(String, nullable=True)   # ALLOWED / RESTRICTED / BLOCKED
    policy_reason = Column(String, nullable=True)
    
    user = relationship("User")
    messages = relationship("ConversationMessage", back_populates="conversation", cascade="all, delete-orphan")
    tasks = relationship("AgentTask", back_populates="conversation")


class ConversationMessage(Base):
    """Represents a single message (from user or AI) within a conversation."""
    __tablename__ = "conversation_messages"

    id = Column(Integer, primary_key=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=False)
    role = Column(String, nullable=False)  # "user" or "ai"
    content = Column(Text, nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())

    conversation = relationship("Conversation", back_populates="messages")
