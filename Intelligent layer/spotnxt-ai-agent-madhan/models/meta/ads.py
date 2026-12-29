# models/ads.py
"""
New models for storing Ads, Creatives, and Ad Performance History.
"""
import enum
from sqlalchemy import (
    Column,
    Integer,
    String,
    Text,
    ForeignKey,
    TIMESTAMP,
    Float,
    Date,
    UniqueConstraint,
    Enum as SAEnum
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.types import Numeric
from db.base import Base


# --- Enums ---
class CreativeSource(str, enum.Enum):
    META_IMPORT = "META_IMPORT"
    USER_UPLOAD = "USER_UPLOAD"


class CreativeAssetType(str, enum.Enum):
    IMAGE = "IMAGE"
    VIDEO = "VIDEO"
    CAROUSEL = "CAROUSEL"
    COPY_ONLY = "COPY_ONLY"


# --- 1. CREATIVE LIBRARY TABLE ---
class CreativeLibrary(Base):
    """
    Central vault for ALL creatives (Meta imports AND user uploads).
    Stores AI audit insights permanently for historical analysis.
    """
    __tablename__ = "creative_library"

    id = Column(Integer, primary_key=True, index=True)
    
    # Source tracking
    source = Column(SAEnum(CreativeSource), nullable=False, default=CreativeSource.META_IMPORT)
    external_id = Column(String(100), nullable=True, index=True)  # fb_creative_id if from Meta
    
    # Basic info
    name = Column(String, nullable=True)
    asset_type = Column(SAEnum(CreativeAssetType), nullable=False, default=CreativeAssetType.IMAGE)
    
    # Asset URLs
    file_url = Column(Text, nullable=True)  # Primary image/video URL
    thumbnail_url = Column(Text, nullable=True)  # Video thumbnail
    
    # Ad Copy (Headline, Body, CTA)
    text_content = Column(JSONB, nullable=True)  # {"headline": "...", "body": "...", "cta": "..."}
    
    # AI Analysis (CORE FEATURE)
    ai_analysis_json = Column(JSONB, nullable=True)  # Full structured audit (hooks, tone, scores)
    ai_summary = Column(Text, nullable=True)  # One-liner summary (e.g., "Good visual, weak hook")
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    updated_at = Column(TIMESTAMP(timezone=True), onupdate=func.now())
    
    # Relationships
    ads = relationship("MetaAd", back_populates="creative")


# --- 2. META ADS TABLE ---
class MetaAd(Base):
    """
    Represents an actual Ad running on Meta.
    Connects Strategy (Ad Set) to Content (Creative).
    """
    __tablename__ = "meta_ads"

    id = Column(Integer, primary_key=True, index=True)
    fb_ad_id = Column(String(50), unique=True, nullable=False, index=True)
    
    # Foreign Keys
    ad_set_id = Column(Integer, ForeignKey("meta_ad_sets.id"), nullable=False, index=True)
    creative_id = Column(Integer, ForeignKey("creative_library.id"), nullable=True, index=True)
    
    # Ad Info
    name = Column(Text, nullable=False)
    status = Column(String(50))  # ACTIVE, PAUSED, ARCHIVED, DELETED
    effective_status = Column(String(50))
    preview_shareable_link = Column(Text, nullable=True)
    
    created_time = Column(TIMESTAMP(timezone=True), nullable=True)
    updated_time = Column(TIMESTAMP(timezone=True), nullable=True)
    
    # Relationships
    ad_set = relationship("MetaAdSet", back_populates="ads")
    creative = relationship("CreativeLibrary", back_populates="ads")
    daily_summaries = relationship("AdDailySummary", back_populates="ad", cascade="all, delete-orphan")


# --- 3. AD DAILY SUMMARY TABLE ---
class AdDailySummary(Base):
    """
    Stores daily performance metrics for each ad.
    Enables historical analysis even for deleted ads.
    """
    __tablename__ = "ad_daily_summary"

    id = Column(Integer, primary_key=True, index=True)
    ad_id = Column(Integer, ForeignKey("meta_ads.id"), nullable=False, index=True)
    date = Column(Date, nullable=False, index=True)

    # Core Metrics
    spend = Column(Numeric(10, 2), default=0)
    impressions = Column(Integer, default=0)
    clicks = Column(Integer, default=0)
    reach = Column(Integer, default=0)
    conversions = Column(Integer, default=0)
    revenue = Column(Numeric(10, 2), default=0)

    # Calculated Metrics
    ctr = Column(Float, default=0.0)
    cpc = Column(Numeric(10, 2), default=0)
    cpm = Column(Numeric(10, 2), default=0)
    cpa = Column(Numeric(10, 2), default=0)
    roas = Column(Float, default=0.0)

    # Relationships
    ad = relationship("MetaAd", back_populates="daily_summaries")

    __table_args__ = (
        UniqueConstraint('ad_id', 'date', name='_ad_date_summary_uc'),
    )
