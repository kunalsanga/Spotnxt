# models/meta/audience.py
"""
Database model for Meta Custom Audiences.

Stores every audience created/managed through the SpotNXT system
whether pixel-based (WARM/HOT) or customer-list based (CUSTOM_LIST).
"""

import enum
from sqlalchemy import (
    Column, Integer, String, Text, ForeignKey,
    TIMESTAMP, BigInteger, Enum as SAEnum,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from db.base import Base


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class AudienceType(str, enum.Enum):
    COLD        = "COLD"          # Interest / Lookalike (not stored, just tagged)
    WARM        = "WARM"          # Website visitors / Page engagers (pixel)
    HOT         = "HOT"           # Add-to-cart / Checkout initiators (pixel)
    CUSTOM_LIST = "CUSTOM_LIST"   # Uploaded customer email/phone list


class AudienceSubtype(str, enum.Enum):
    CUSTOM     = "CUSTOM"      # Customer list (hashed PII)
    WEBSITE    = "WEBSITE"     # Pixel-based website visitors
    ENGAGEMENT = "ENGAGEMENT"  # Page/IG engagement
    VIDEO      = "VIDEO"       # Video views


class AudienceStatus(str, enum.Enum):
    PENDING   = "PENDING"    # Created on Meta, not yet populated
    UPLOADING = "UPLOADING"  # Currently uploading user records
    READY     = "READY"      # Fully populated and usable in ad sets
    FAILED    = "FAILED"     # Upload failed


# ---------------------------------------------------------------------------
# MetaAudience Table
# ---------------------------------------------------------------------------

class MetaAudience(Base):
    """
    Tracks every Meta Custom Audience created via SpotNXT.

    For CUSTOM_LIST audiences: created by uploading hashed customer data.
    For WARM/HOT audiences: created by AudienceBuilder via pixel events.
    """
    __tablename__ = "meta_audiences"

    id = Column(Integer, primary_key=True, index=True)

    # --- Ownership ---
    user_id       = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    ad_account_id = Column(Integer, ForeignKey("meta_ad_accounts.id"), nullable=False, index=True)

    # --- Meta reference ---
    meta_audience_id = Column(String(50), nullable=True, unique=True, index=True)

    # --- Classification ---
    audience_type = Column(SAEnum(AudienceType),    nullable=False, default=AudienceType.CUSTOM_LIST)
    subtype       = Column(SAEnum(AudienceSubtype), nullable=False, default=AudienceSubtype.CUSTOM)

    # --- Details ---
    name        = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)

    # --- Customer-list specific ---
    # Number of records successfully uploaded (for CUSTOM_LIST type)
    record_count        = Column(BigInteger, nullable=True)
    # Schema used for upload: e.g. ["EMAIL", "PHONE", "FN", "LN"]
    upload_schema       = Column(JSONB, nullable=True)
    # Last upload session info
    last_upload_session = Column(JSONB, nullable=True)

    # --- Status ---
    status = Column(SAEnum(AudienceStatus), nullable=False, default=AudienceStatus.PENDING)

    # --- Timestamps ---
    created_at  = Column(TIMESTAMP(timezone=True), server_default=func.now())
    updated_at  = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now())

    # --- Relationships ---
    user       = relationship("User")
    ad_account = relationship("MetaAdAccount")
