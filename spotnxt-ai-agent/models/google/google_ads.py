# google_models/google_ads.py

from sqlalchemy import Column, Integer, String, ForeignKey, TIMESTAMP
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from db.base import Base

class GoogleAd(Base):
    __tablename__ = "google_ads"

    id = Column(Integer, primary_key=True, index=True)
    ad_group_id = Column(Integer, ForeignKey("google_ad_groups.id"), nullable=False, index=True)
    
    # Google's internal ID for the ad
    ad_id = Column(String(50), unique=True, nullable=False, index=True)
    
    status = Column(String(100), nullable=False) # ENABLED, PAUSED, REMOVED
    ad_type = Column(String(100), nullable=False) # RESPONSIVE_SEARCH_AD, EXPANDED_TEXT_AD, etc.
    
    # Google ads consist of multiple dynamic assets rather than fixed image/text
    headlines = Column(JSONB, nullable=True) # List of headline text
    descriptions = Column(JSONB, nullable=True) # List of description text
    final_urls = Column(JSONB, nullable=True) # List of landing page URLs
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    updated_at = Column(TIMESTAMP(timezone=True), onupdate=func.now())
    
    # Relationships
    ad_group = relationship("GoogleAdGroup", back_populates="ads")
