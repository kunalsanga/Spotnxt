
from sqlalchemy import Column, Integer, String, TIMESTAMP, Boolean, DateTime, ForeignKey, JSON
from sqlalchemy.sql import text
from sqlalchemy.orm import relationship

from db.base import Base
# Import the SubscriptionPlan model to create the relationship
from .subscription import SubscriptionPlan

class User(Base):
    __tablename__ = "users"

    # Core User Information
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True, nullable=False)
    full_name = Column(String, nullable=True)
    image = Column(String, nullable=True)
    workspace_name = Column(String, nullable=True)
    
    # Authentication & Authorization
    oauth_provider = Column(String, nullable=True)
    oauth_id = Column(String, unique=True, nullable=True)
    is_verified = Column(Boolean, default=False)
    is_active = Column(Boolean, default=True)
    is_admin = Column(Boolean, default=False)
    is_trial = Column(Boolean, default=False)
    trial_start = Column(DateTime, nullable=True)
    trial_end = Column(DateTime, nullable=True)
    credits = Column(Integer, default=0) # If you haven't added this yet

    # 2. UTM / Marketing Tracking
    utm_source = Column(String, nullable=True)
    utm_medium = Column(String, nullable=True)
    utm_campaign = Column(String, nullable=True)
    utm_term = Column(String, nullable=True)
    utm_content = Column(String, nullable=True)
    
    # 3. First Touch (Stores the full JSON cookie data)
    first_touch = Column(JSON, nullable=True)
    
    hashed_password = Column(String, nullable=True)  # Stores the password hash
    otp_code = Column(String, nullable=True)         # Stores the temporary 6-digit OTP
    otp_expires_at = Column(DateTime, nullable=True) # Stores when the OTP expires


    # Credits & Referral System
    # credits = Column(Integer, default=0, nullable=False) # DUPLICATE - Removed
    referral_code = Column(String, unique=True, index=True, nullable=True)
    referred_by = Column(String, nullable=True)
    
    # Channel Partner Attribution (separate from user-to-user referrals)
    partner_id = Column(Integer, ForeignKey("partners.id"), nullable=True, index=True)
    
    # --- UPDATED SUBSCRIPTION & PAYMENT DETAILS ---
    is_premium = Column(Boolean, default=False) 
    subscription_active = Column(Boolean, default=False, nullable=False)
    subscription_expiry = Column(DateTime, nullable=True)
    payment_customer_id = Column(String, unique=True, nullable=True)

    # This is the foreign key linking to the subscription_plans table.
    subscription_plan_id = Column(Integer, ForeignKey('subscription_plans.id'), nullable=True)

    # Preference
    default_ad_account_id = Column(String, nullable=True, index=True)
    
    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=text("TIMEZONE('Asia/Kolkata', now())"))
    updated_at = Column(TIMESTAMP(timezone=True), server_default=text("TIMEZONE('Asia/Kolkata', now())"), onupdate=text("TIMEZONE('Asia/Kolkata', now())"))

    # --- RELATIONSHIPS ---
    
    # This relationship allows easy access to the user's plan details.
    # e.g., `current_user.plan.name`, `current_user.plan.price`
    plan = relationship("SubscriptionPlan")
    
    # Existing relationships
    meta_oauth_accounts = relationship("MetaOAuthAccount", back_populates="user", cascade="all, delete-orphan")
    credit_transactions = relationship("CreditTransaction", back_populates="user", cascade="all, delete-orphan")

    # --- THIS IS THE FIX ---
    # Adds the reverse side of the relationship from the Recommendation model
    recommendations = relationship("Recommendation", back_populates="user")
    
    # Google Ads relationship
    google_ad_accounts = relationship("GoogleAdAccount", back_populates="user", cascade="all, delete-orphan")
    
    # AI Tasks relationship
    tasks = relationship("AgentTask", back_populates="user", cascade="all, delete-orphan")
    
    # Channel Partner relationship
    partner = relationship("Partner", back_populates="referred_users", foreign_keys=[partner_id])