
from sqlalchemy import Column, Integer, String, Date, Numeric, Float, TIMESTAMP, func
from db.base import Base

class AudienceDemographics(Base):
    """
    Stores demographic performance data (age, gender, etc.) 
    for campaigns, adsets, and ads.
    """
    __tablename__ = "audience_demographics"

    id = Column(Integer, primary_key=True, index=True)
    date = Column(Date, nullable=False, index=True)
    level = Column(String(50), nullable=False, index=True) # campaign, adset, ad
    
    # Facebook IDs are strings in this schema
    campaign_id = Column(String(50), nullable=True, index=True)
    adset_id = Column(String(50), nullable=True, index=True)
    ad_id = Column(String(50), nullable=True, index=True)
    
    breakdown_type = Column(String(100), nullable=False, index=True) # age, gender, etc.
    breakdown_value = Column(String(100), nullable=False, index=True)
    
    impressions = Column(Integer, default=0)
    clicks = Column(Integer, default=0)
    spend = Column(Numeric(10, 2), default=0)
    reach = Column(Integer, default=0)
    ctr = Column(Float, default=0)
    
    last_updated = Column(TIMESTAMP(timezone=True), server_default=func.now(), onupdate=func.now())
