# models/campaign_creation.py
"""
Database models for the Campaign Creation, Publishing, and Policy Guard system.

Tables:
  - campaign_publish_log       : Full audit trail of every publish attempt
  - image_upload_registry      : Tracks Meta image uploads (image_hash → url)
  - policy_violation_log       : Records every policy check for compliance
"""

import enum
from sqlalchemy import (
    Column,
    Integer,
    String,
    Text,
    ForeignKey,
    TIMESTAMP,
    Boolean,
    Enum as SAEnum,
    BigInteger,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from db.base import Base


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class PublishStatus(str, enum.Enum):
    PENDING    = "PENDING"      # Initiated, not yet sent to Meta
    VALIDATING = "VALIDATING"   # Policy check in progress
    REJECTED   = "REJECTED"     # Failed policy validation
    PUBLISHING = "PUBLISHING"   # Calls to Meta in progress
    SUCCESS    = "SUCCESS"      # All 5 steps completed
    FAILED     = "FAILED"       # One of the 5 Meta steps failed


class PublishSource(str, enum.Enum):
    AI_GENERATED  = "AI_GENERATED"   # Campaign suggested by the AI agent
    AUDIT_EDIT    = "AUDIT_EDIT"     # Edit applied from audit suggestion
    MANUAL        = "MANUAL"         # Directly submitted by the user


class PolicyDecision(str, enum.Enum):
    ALLOWED    = "ALLOWED"
    RESTRICTED = "RESTRICTED"
    REJECTED   = "REJECTED"


# ---------------------------------------------------------------------------
# 1. Campaign Publish Log
# ---------------------------------------------------------------------------

class CampaignPublishLog(Base):
    """
    Full audit trail for every campaign publish attempt.

    Lifecycle:
        PENDING → VALIDATING → PUBLISHING → SUCCESS
                              ↘ REJECTED (policy)
                              ↘ FAILED   (Meta API error at any stage)
    """
    __tablename__ = "campaign_publish_log"

    id = Column(Integer, primary_key=True, index=True)

    # --- Ownership ---
    user_id       = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    ad_account_id = Column(Integer, ForeignKey("meta_ad_accounts.id"), nullable=False, index=True)

    # --- Idempotency ---
    # SHA-256 hash of (user_id + campaign_name + truncated-minute-timestamp)
    # Prevents duplicate submissions on double-click.
    idempotency_key = Column(String(64), unique=True, nullable=False, index=True)

    # --- Source tracking ---
    source = Column(SAEnum(PublishSource), nullable=False, default=PublishSource.MANUAL)

    # --- AI vs User values ---
    # Values the AI originally suggested
    ai_generated_params  = Column(JSONB, nullable=True)
    # Values the user edited before publishing
    user_edited_params   = Column(JSONB, nullable=True)
    # The final payload actually sent to Meta (may differ from both)
    final_published_params = Column(JSONB, nullable=True)

    # --- Meta IDs (filled as each step succeeds) ---
    fb_campaign_id  = Column(String(50), nullable=True, index=True)
    fb_adset_id     = Column(String(50), nullable=True)
    fb_creative_id  = Column(String(50), nullable=True)
    fb_ad_id        = Column(String(50), nullable=True)

    # --- Publish state ---
    status          = Column(SAEnum(PublishStatus), nullable=False, default=PublishStatus.PENDING)
    failed_stage    = Column(String(50), nullable=True)   # e.g. "adset_creation"
    meta_error_json = Column(JSONB, nullable=True)        # Raw Meta error payload

    # --- Policy check result (FK to policy_violation_log) ---
    policy_log_id = Column(Integer, ForeignKey("policy_violation_log.id"), nullable=True)

    # --- Timestamps ---
    created_at  = Column(TIMESTAMP(timezone=True), server_default=func.now())
    finished_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # --- Relationships ---
    user          = relationship("User")
    ad_account    = relationship("MetaAdAccount")
    policy_log    = relationship("PolicyViolationLog", back_populates="publish_logs")
    image_uploads = relationship("ImageUploadRegistry", back_populates="publish_log")


# ---------------------------------------------------------------------------
# 2. Image Upload Registry
# ---------------------------------------------------------------------------

class ImageUploadRegistry(Base):
    """
    Stores metadata for every image uploaded to the Meta Ad Account media library.
    The image_hash returned by Meta is required when building Ad Creatives.
    """
    __tablename__ = "image_upload_registry"

    id = Column(Integer, primary_key=True, index=True)

    # --- Ownership ---
    user_id            = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    ad_account_id      = Column(Integer, ForeignKey("meta_ad_accounts.id"), nullable=False, index=True)

    # --- Meta references ---
    image_hash         = Column(String(100), nullable=False, index=True)
    image_url          = Column(Text, nullable=True)   # Permanent CDN URL from Meta

    # --- File metadata ---
    original_filename  = Column(String(255), nullable=True)
    file_size_bytes    = Column(BigInteger, nullable=True)
    mime_type          = Column(String(50), nullable=True)   # e.g. "image/jpeg"

    # --- Optional link to publish log ---
    publish_log_id     = Column(Integer, ForeignKey("campaign_publish_log.id"), nullable=True)

    # --- Timestamps ---
    uploaded_at        = Column(TIMESTAMP(timezone=True), server_default=func.now())

    # --- Relationships ---
    user         = relationship("User")
    ad_account   = relationship("MetaAdAccount")
    publish_log  = relationship("CampaignPublishLog", back_populates="image_uploads")


# ---------------------------------------------------------------------------
# 3. Policy Violation Log
# ---------------------------------------------------------------------------

class PolicyViolationLog(Base):
    """
    Immutable record of every policy evaluation performed before a campaign publish.
    Stores the full context so violations can be reviewed later for compliance.
    """
    __tablename__ = "policy_violation_log"

    id = Column(Integer, primary_key=True, index=True)

    # --- Context ---
    user_id       = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    ad_account_id = Column(Integer, ForeignKey("meta_ad_accounts.id"), nullable=True, index=True)

    # --- Inputs evaluated ---
    ad_copy_text      = Column(Text, nullable=True)         # primary_text + headline + description
    targeting_json    = Column(JSONB, nullable=True)         # The targeting object checked
    destination_url   = Column(Text, nullable=True)          # Landing page URL

    # --- Decision ---
    decision          = Column(SAEnum(PolicyDecision), nullable=False)
    # Full list of violations: [{"rule": "personal_attributes", "severity": "ERROR", "message": "..."}]
    violations        = Column(JSONB, nullable=False, default=list)

    # --- Timestamps ---
    checked_at = Column(TIMESTAMP(timezone=True), server_default=func.now())

    # --- Relationships ---
    user        = relationship("User")
    publish_logs = relationship("CampaignPublishLog", back_populates="policy_log")
