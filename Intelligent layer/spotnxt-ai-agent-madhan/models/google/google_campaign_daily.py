# google_models/google_campaign_daily.py

from sqlalchemy import Column, Integer, Float, ForeignKey, Date, UniqueConstraint
from sqlalchemy.orm import relationship
from sqlalchemy.types import Numeric
from db.base import Base

class GoogleCampaignDaily(Base):
    """
    Stores a daily high-level snapshot of a Google campaign's performance.
    """
    __tablename__ = "google_campaign_daily"

    id = Column(Integer, primary_key=True)
    campaign_id = Column(Integer, ForeignKey("google_campaigns.id"), nullable=False, index=True)
    date = Column(Date, nullable=False, index=True)
    
    # --- Core Performance Metrics ---
    cost = Column(Numeric(10, 2), nullable=False) # Spend metric equivalent
    impressions = Column(Integer)
    clicks = Column(Integer)
    conversions = Column(Float) # Google allows fractional conversions
    conversion_value = Column(Numeric(10, 2)) # Revenue metric equivalent

    # --- Calculated & Google-Specific Metrics ---
    ctr = Column(Float)
    average_cpc = Column(Numeric(10, 2))
    cost_per_conversion = Column(Numeric(10, 2)) # CPA equivalent
    roas = Column(Float)
    
    # Google exclusive metrics
    # Quality Score is historically trackable, but more common at keyword level.
    # Included here for aggregation/averaging.
    average_quality_score = Column(Float, nullable=True) 
    search_impression_share = Column(Float, nullable=True) # Percentage (e.g., 0.85 = 85%)

    # --- Database Constraints ---
    __table_args__ = (UniqueConstraint('campaign_id', 'date', name='_google_campaign_date_summary_uc'),)

    # --- Relationships ---
    campaign = relationship("GoogleCampaign", back_populates="daily_summaries")
