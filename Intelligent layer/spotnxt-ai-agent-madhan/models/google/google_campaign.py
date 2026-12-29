# google_models/google_campaign.py

from sqlalchemy import Column, Integer, String, Float, ForeignKey, TIMESTAMP, Text
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from db.base import Base

class GoogleCampaign(Base):
    __tablename__ = "google_campaigns"

    id = Column(Integer, primary_key=True, index=True)
    ad_account_id = Column(Integer, ForeignKey("google_ad_accounts.id"), nullable=False, index=True)
    
    # Google's internal ID for the campaign
    campaign_id = Column(String(50), unique=True, nullable=False, index=True)
    name = Column(Text, nullable=False)
    
    status = Column(String(100), nullable=False) # ENABLED, PAUSED, REMOVED
    campaign_type = Column(String(100), nullable=False) # SEARCH, DISPLAY, VIDEO, PERFORMANCE_MAX
    bidding_strategy = Column(String(100), nullable=True) # MAXIMIZE_CLICKS, TARGET_ROAS, TARGET_CPA
    
    # Google sets daily budgets at the campaign level
    daily_budget = Column(Float, nullable=True)
    
    start_time = Column(TIMESTAMP(timezone=True), nullable=True)
    end_time = Column(TIMESTAMP(timezone=True), nullable=True)
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    updated_at = Column(TIMESTAMP(timezone=True), onupdate=func.now())
    
    # Relationships
    ad_account = relationship("GoogleAdAccount", back_populates="campaigns")
    ad_groups = relationship("GoogleAdGroup", back_populates="campaign", cascade="all, delete-orphan")
    daily_summaries = relationship("GoogleCampaignDaily", back_populates="campaign", cascade="all, delete-orphan")
