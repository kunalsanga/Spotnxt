# models/ad_set.py
import uuid
from sqlalchemy import (
    Column, 
    String, 
    Integer, 
    Float, 
    DateTime, 
    ForeignKey, 
    Index,
    String
)
from sqlalchemy.orm import relationship
from sqlalchemy.dialects.postgresql import JSONB
from db.base import Base

class MetaAdSet(Base):
    __tablename__ = "meta_ad_sets"

    id = Column(Integer, primary_key=True, index=True)
    fb_ad_set_id = Column(String(50), nullable=False, unique=True)
    
    # Foreign key to the MetaCampaign model
    campaign_id = Column(Integer, ForeignKey("meta_campaigns.id"), nullable=False, index=True)
    
    daily_summaries = relationship(
        "AdSetDailySummary",
        back_populates="ad_set",
        cascade="all, delete-orphan"
    )
    # --- Relationships ---
    # Defines the 'campaign' side of the relationship
    campaign = relationship("MetaCampaign", back_populates="ad_sets")
    
    # Relationship to child Ads
    ads = relationship("MetaAd", back_populates="ad_set", cascade="all, delete-orphan")
    
    # --- Ad Set Data Fields ---
    name = Column(String, nullable=False)
    status = Column(String(100))
    budget_type = Column(String(50)) # e.g., 'DAILY', 'LIFETIME'
    budget_value = Column(Float)
    start_time = Column(DateTime(timezone=True))
    end_time = Column(DateTime(timezone=True))
    
    # Store the complex targeting data as JSON
    targeting = Column(JSONB)

    # --- Table Arguments ---
    __table_args__ = (
        Index('ix_meta_ad_sets_fb_ad_set_id', 'fb_ad_set_id', unique=True),
    )