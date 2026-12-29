# google_models/google_ad_account.py

from sqlalchemy import Column, Integer, String, ForeignKey, TIMESTAMP
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from db.base import Base

class GoogleAdAccount(Base):
    __tablename__ = "google_ad_accounts"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    
    # The 10-digit Google Ads Customer ID (format: 123-456-7890 often stored without dashes)
    google_customer_id = Column(String(50), unique=True, nullable=False, index=True)
    name = Column(String(255), nullable=True)
    
    # OAuth and Google Ads API specific fields
    oauth_refresh_token = Column(String(500), nullable=True)
    developer_token = Column(String(255), nullable=True)
    manager_customer_id = Column(String(50), nullable=True) # If managed by an MCC
    
    status = Column(String(50), default="ACTIVE")
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    updated_at = Column(TIMESTAMP(timezone=True), onupdate=func.now())
    
    # Relationships
    user = relationship("User", back_populates="google_ad_accounts")
    campaigns = relationship("GoogleCampaign", back_populates="ad_account", cascade="all, delete-orphan")
