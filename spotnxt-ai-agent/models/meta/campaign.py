# /models/campaign.py

import enum
from sqlalchemy import (
    Column,
    Integer,
    String,
    Text,
    ForeignKey,
    TIMESTAMP,
    Enum as SQLAlchemyEnum,
    Date,
    UniqueConstraint,
    Float
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from sqlalchemy.types import Numeric
from db.base import Base

# --- Main Campaign Table Model (UPDATED) ---

class MetaCampaign(Base):
    __tablename__ = "meta_campaigns"
    id = Column(Integer, primary_key=True, index=True)
    fb_campaign_id = Column(String(50), unique=True, nullable=False, index=True)
    ad_account_id = Column(Integer, ForeignKey("meta_ad_accounts.id"), nullable=False, index=True)
    name = Column(Text, nullable=False)
    status = Column(String(100), nullable=False)
    objective = Column(String(100), nullable=False)
    daily_budget = Column(Integer, nullable=True)
    lifetime_budget = Column(Integer, nullable=True)
    start_time = Column(TIMESTAMP(timezone=True), nullable=True)
    stop_time = Column(TIMESTAMP(timezone=True), nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    updated_at = Column(TIMESTAMP(timezone=True), onupdate=func.now())
    
    ad_account = relationship("MetaAdAccount", back_populates="campaigns")
    
    daily_summaries = relationship(
        "CampaignDailySummary", 
        back_populates="campaign", 
        cascade="all, delete-orphan", 
        order_by="desc(CampaignDailySummary.date)"
    )
    
    breakdown_insights = relationship(
        "CampaignBreakdownInsights", 
        back_populates="campaign", 
        cascade="all, delete-orphan"
    )

    # --- THIS IS THE NEWLY ADDED RELATIONSHIP ---
    ad_sets = relationship(
        "MetaAdSet", 
        back_populates="campaign", 
        cascade="all, delete-orphan"
    )


# --- MODEL 1: Daily Summary (Unchanged) ---
class CampaignDailySummary(Base):
    """
    Stores a daily high-level snapshot of a campaign's performance.
    """
    __tablename__ = "campaign_daily_summary"

    id = Column(Integer, primary_key=True)
    campaign_id = Column(Integer, ForeignKey("meta_campaigns.id"), nullable=False, index=True)
    date = Column(Date, nullable=False, index=True)
    
    # --- Core Performance Metrics ---
    spend = Column(Numeric(10, 2), nullable=False)
    impressions = Column(Integer)
    clicks = Column(Integer)
    reach = Column(Integer)
    conversions = Column(Integer)
    revenue = Column(Numeric(10, 2))

    # --- Calculated & Relational Metrics ---
    ctr = Column(Float)
    cpc = Column(Numeric(10, 2))
    cpm = Column(Numeric(10, 2))
    cpa = Column(Numeric(10, 2))
    roas = Column(Float)
    frequency = Column(Float)

    # --- Database Constraints ---
    __table_args__ = (UniqueConstraint('campaign_id', 'date', name='_campaign_date_summary_uc'),)

    # --- Relationships ---
    campaign = relationship("MetaCampaign", back_populates="daily_summaries")


# --- MODEL 2: Breakdown Insights (Unchanged) ---
class CampaignBreakdownInsights(Base):
    """
    Stores granular daily insights, broken down by a specific dimension
    (e.g., age, gender, platform).
    """
    __tablename__ = "campaign_breakdown_insights"

    id = Column(Integer, primary_key=True)
    campaign_id = Column(Integer, ForeignKey("meta_campaigns.id"), nullable=False, index=True)
    date = Column(Date, nullable=False, index=True)

    # --- Breakdown Fields ---
    breakdown_type = Column(String(100), nullable=False, index=True) # e.g., 'age', 'gender', 'publisher_platform'
    breakdown_value = Column(String(100), nullable=False, index=True) # e.g., '25-34', 'female', 'instagram'

    # --- Core Metrics (same as summary, but for the breakdown) ---
    spend = Column(Numeric(10, 2), nullable=False)
    impressions = Column(Integer)
    clicks = Column(Integer)
    reach = Column(Integer)
    conversions = Column(Integer)
    revenue = Column(Numeric(10, 2))
    ctr = Column(Float)
    cpc = Column(Numeric(10, 2))
    cpm = Column(Numeric(10, 2))
    cpa = Column(Numeric(10, 2))
    roas = Column(Float)
    frequency = Column(Float)

    # --- New Database Constraint ---
    __table_args__ = (UniqueConstraint('campaign_id', 'date', 'breakdown_type', 'breakdown_value', name='_campaign_date_breakdown_uc'),)

    # --- Relationships ---
    campaign = relationship("MetaCampaign", back_populates="breakdown_insights")