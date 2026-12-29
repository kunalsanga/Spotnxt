import uuid
from sqlalchemy import Column, Integer, String, JSON, ForeignKey, Text, Boolean, DateTime
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from db.base import Base

class AgentTask(Base):
    """
    Represents a single, stateful run of an AI agent workflow in the database.
    """
    __tablename__ = 'agent_tasks'

    id = Column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(Integer, ForeignKey('users.id'), nullable=False, index=True)
    conversation_id = Column(Integer, ForeignKey('conversations.id'), nullable=True, index=True)
    
    ad_account_id = Column(String, nullable=True, index=True)
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    status = Column(String, nullable=False, default='PENDING', index=True)
    
    previous_status = Column(String, nullable=True)

    task_type = Column(String, nullable=False, default="ANALYSIS", index=True)
    source_task_id = Column(PG_UUID(as_uuid=True), ForeignKey("agent_tasks.id"), nullable=True)
    initial_requirement = Column(JSON, nullable=True)
    final_report = Column(JSON, nullable=True)
    user_clarification = Column(Text, nullable=True)
    is_approved = Column(Boolean, nullable=True, default=None)

    approved_actions = Column(JSON, nullable=True)

    # Relationships
    user = relationship("User", back_populates="tasks")
    conversation = relationship("Conversation", back_populates="tasks")
    
    # Adds the reverse side of the relationship from the Recommendation model
    recommendations = relationship("Recommendation", back_populates="agent_task")

    # This completes the link from creative_asset.py
    creative_asset_analyses = relationship("CreativeAssetAnalysis", back_populates="agent_task")
