from sqlalchemy import Column, Integer, String, ForeignKey, Text, TIMESTAMP, Float
from db.base import Base
from sqlalchemy.sql import func, text
from sqlalchemy.orm import relationship
from .campaign import MetaCampaign





class MetaAdAccount(Base):
    __tablename__ = "meta_ad_accounts"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    fb_account_id = Column(String(50), unique=True, nullable=False)
    name = Column(Text)
    currency = Column(Text)
    timezone = Column(Text)
    access_token = Column(Text)
    meta_oauth_account_id = Column(Integer, ForeignKey("meta_oauth_accounts.id"))  
    created_at = Column(TIMESTAMP(timezone=True), server_default=text("TIMEZONE('Asia/Kolkata', now())"))    
    # Meta Pixel ID — optional, stored once so it doesn't need to be passed every API call
    pixel_id = Column(String(50), nullable=True)

    meta_oauth_account = relationship("MetaOAuthAccount", back_populates="meta_ad_accounts")
    ad_scores = relationship("AdScore", backref="meta_ad_account", cascade="all, delete-orphan")
    campaigns = relationship(
        "MetaCampaign", 
        back_populates="ad_account", 
        cascade="all, delete-orphan"
    )



class MetaOAuthAccount(Base):
    __tablename__ = "meta_oauth_accounts"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    fb_user_id = Column(String, unique=True, nullable=False)  # Facebook user ID for this Meta OAuth login
    access_token = Column(Text, nullable=False)
    token_expires_at = Column(TIMESTAMP(timezone=True), server_default=text("TIMEZONE('Asia/Kolkata', now())"))
    created_at = Column(TIMESTAMP(timezone=True), server_default=text("TIMEZONE('Asia/Kolkata', now())"))

    user = relationship("User", back_populates="meta_oauth_accounts")
    meta_ad_accounts = relationship("MetaAdAccount", back_populates="meta_oauth_account")


class AdScore(Base):
    __tablename__ = "ad_scores"
    id = Column(Integer, primary_key=True, index=True)
    fb_account_id = Column(String(50), ForeignKey("meta_ad_accounts.fb_account_id"))
    score = Column(Float)
    explanation = Column(Text)
    recommendations = Column(Text)
    created_at = Column(TIMESTAMP(timezone=True), server_default=text("TIMEZONE('Asia/Kolkata', now())"))
