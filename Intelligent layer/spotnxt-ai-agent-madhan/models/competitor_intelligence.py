from sqlalchemy import Column, String, Integer, DateTime, JSON
from sqlalchemy.sql import func
from sqlalchemy.dialects.postgresql import UUID
import uuid
from db.competitor_session import CompetitorBase

class CompetitorAd(CompetitorBase):
    """
    Stores structured fingerprints of winning competitor ads.
    Separated from user data for performance and logic isolation.
    """
    __tablename__ = "competitor_ads"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Uniqueness constraint prevents saving the same ad twice
    ad_id = Column(String, unique=True, index=True, nullable=False)
    
    # Fast filtering fields (Indexed)
    industry = Column(String, index=True, nullable=False)
    objective = Column(String, index=True, nullable=False)
    
    # The "Brain" - The structured fingerprint data
    fingerprint_json = Column(JSON, nullable=False)
    
    # Longevity Tracking ("Winning" signal)
    start_date = Column(DateTime(timezone=True))
    last_seen = Column(DateTime(timezone=True), server_default=func.now())
    days_active = Column(Integer, default=0)

    created_at = Column(DateTime(timezone=True), server_default=func.now())