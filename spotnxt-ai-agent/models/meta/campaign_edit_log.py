# models/meta/campaign_edit_log.py
"""
Database model for tracking every campaign edit for full audit trail.
Each row = one field changed on one entity.
"""

from sqlalchemy import (
    Column,
    Integer,
    String,
    Text,
    ForeignKey,
    TIMESTAMP,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from db.base import Base


class CampaignEditLog(Base):
    """
    Immutable audit log for every campaign edit operation.

    One row per field per entity per edit request.
    Enables:
      - Full edit history timeline
      - Rollback to previous values
      - Compliance audit trail
    """
    __tablename__ = "campaign_edit_log"

    id = Column(Integer, primary_key=True, index=True)

    # --- Who edited ---
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)

    # --- What was edited ---
    entity_type = Column(String(20), nullable=False, index=True)  # "campaign", "adset", "ad", "creative_swap"
    entity_fb_id = Column(String(50), nullable=False, index=True)  # Meta FB ID of entity

    # --- What changed ---
    field_name = Column(String(100), nullable=False)  # e.g. "daily_budget", "targeting", "status"
    old_value = Column(JSONB, nullable=True)  # Previous value (fetched before update)
    new_value = Column(JSONB, nullable=True)  # New value sent to Meta

    # --- Result ---
    status = Column(String(20), nullable=False, default="pending")  # "success", "failed", "skipped"
    error_message = Column(Text, nullable=True)

    # --- Context ---
    ad_account_id = Column(String(50), nullable=True)  # act_XXX for quick filtering
    campaign_fb_id = Column(String(50), nullable=True, index=True)  # Parent campaign for grouping

    # --- Timestamps ---
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())

    # --- Relationships ---
    user = relationship("User")
