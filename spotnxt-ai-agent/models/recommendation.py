import enum
import uuid
from sqlalchemy import (
    Column,
    String,
    ForeignKey,
    TIMESTAMP,
    Text,
    Integer,
    Enum as SQLAlchemyEnum
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from db.base import Base

# --- Enums for Status and Type ---
# Using Enums is safer and more scalable than raw strings in the DB.

class RecommendationStatus(str, enum.Enum):
    """Tracks the lifecycle of a single recommendation."""
    PENDING = "pending"           # Agent generated, waiting for user
    APPROVED = "approved"         # User clicked 'approve', queued for execution
    REJECTED = "rejected"         # User clicked 'reject'
    EXECUTING = "executing"       # System is processing the change
    EXECUTED = "executed"         # Change confirmed live on Meta (or created)
    FAILED = "failed"             # System failed to apply the change
    SUPERSEDED = "superseded"     # A newer recommendation made this one obsolete

class RecommendationType(str, enum.Enum):
    """
    Defines what part of the ad account is being modified.
    Maps to the 'category' from your compiler.
    """
    CAMPAIGN_STATUS_CHANGE = "CAMPAIGN_STATUS_CHANGE"
    CAMPAIGN_BUDGET_CHANGE = "CAMPAIGN_BUDGET_CHANGE"
    CAMPAIGN_CREATION = "CAMPAIGN_CREATION"
    AD_SET_TARGETING_CHANGE = "AD_SET_TARGETING_CHANGE"
    AD_SET_BUDGET_CHANGE = "AD_SET_BUDGET_CHANGE"
    AD_CREATIVE_CHANGE = "AD_CREATIVE_CHANGE"
    AUDIT_FINDING = "AUDIT_FINDING"
    # Add more as your agent's capabilities grow


# --- The Core Recommendation Model ---

class Recommendation(Base):
    """
    This is the central audit log and versioning table.
    It stores every suggested change from the AI agent as a 'diff'.
    """
    __tablename__ = "recommendations"

    # --- Core Identifiers ---
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # --- Context & Ownership ---
    # Assumes your users.id is an Integer. If it's UUID, change this.
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True) 
    source_task_id = Column(UUID(as_uuid=True), ForeignKey("agent_tasks.id"), nullable=False, index=True)

    # --- Categorization & State (Using Enums) ---
    type = Column(
        SQLAlchemyEnum(RecommendationType, name="recommendation_type_enum", create_type=False),
        nullable=False,
        index=True
    )
    status = Column(
        SQLAlchemyEnum(RecommendationStatus, name="recommendation_status_enum", create_type=False),
        nullable=False,
        default=RecommendationStatus.PENDING,
        index=True
    )

    # --- The "Diff" (The Core of Versioning) ---
    target_entity = Column(JSONB, nullable=True) # Ex: {"type": "Campaign", "id": "123", "name": "..."}
    payload = Column(JSONB, nullable=True)       # Ex: {"previous_value": 100, "recommended_value": 120}

    # --- Agent's Justification ---
    reasoning = Column(Text, nullable=True)      # The 'why' from the agent (description)
    impact = Column(Text, nullable=True)         # The projected impact (title)

    # --- Audit Timestamps ---
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    reviewed_at = Column(TIMESTAMP(timezone=True), nullable=True) # When user approved/rejected
    executed_at = Column(TIMESTAMP(timezone=True), nullable=True) # When it was applied

    # --- Relationships ---
    # Allows you to do `recommendation.user` or `recommendation.agent_task`
    user = relationship("User", back_populates="recommendations")
    agent_task = relationship("AgentTask", back_populates="recommendations")
