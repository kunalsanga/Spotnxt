# google_models/google_ad_group.py

from sqlalchemy import Column, Integer, String, Float, ForeignKey, TIMESTAMP
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from db.base import Base

class GoogleAdGroup(Base):
    __tablename__ = "google_ad_groups"

    id = Column(Integer, primary_key=True, index=True)
    campaign_id = Column(Integer, ForeignKey("google_campaigns.id"), nullable=False, index=True)
    
    # Google's internal ID for the ad group
    ad_group_id = Column(String(50), unique=True, nullable=False, index=True)
    name = Column(String(255), nullable=False)
    
    status = Column(String(100), nullable=False) # ENABLED, PAUSED, REMOVED
    
    # CPC Bid for the ad group (often in micros, e.g., $1.00 = 1,000,000)
    cpc_bid_micros = Column(Integer, nullable=True)
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    updated_at = Column(TIMESTAMP(timezone=True), onupdate=func.now())
    
    # Relationships
    campaign = relationship("GoogleCampaign", back_populates="ad_groups")
    ads = relationship("GoogleAd", back_populates="ad_group", cascade="all, delete-orphan")
