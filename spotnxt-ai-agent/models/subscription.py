# models/subscription.py

import enum
from db.base import Base
from sqlalchemy import Column, Integer, String, Float, ForeignKey, Enum as SQLAlchemyEnum
from sqlalchemy.orm import relationship
from sqlalchemy.dialects.postgresql import JSONB  # <-- 1. ADD THIS IMPORT

class BillingCycle(str, enum.Enum):
    MONTHLY = "MONTHLY"
    ANNUAL = "ANNUAL"

class PlanTier(str, enum.Enum):
    STARTER = "STARTER"
    GROWTH = "GROWTH"
    ENTERPRISE = "ENTERPRISE"

class SubscriptionPlan(Base):
    __tablename__ = "subscription_plans"
    
    id = Column(Integer, primary_key=True)
    
    # --- New Structured Data ---
    tier = Column(SQLAlchemyEnum(PlanTier, name="plantier_enum", create_type=False), nullable=False, index=True)
    billing_cycle = Column(SQLAlchemyEnum(BillingCycle, name="billingcycle_enum", create_type=False), nullable=False, index=True)

    name = Column(String, nullable=False) # e.g., "Pro Annual", "Starter Monthly"
    
    price = Column(Float, nullable=False)
    currency = Column(String, default="INR", nullable=False)
    credits_included = Column(Integer, default=0, nullable=False)
    duration_days = Column(Integer, nullable=False) # e.g., 30 or 365
    
    # Key for frontend to show savings
    annual_savings = Column(Float, default=0)

    # --- 2. ADD THIS COLUMN ---
    # This now matches your 'PlanDetails' schema
    features = Column(JSONB, nullable=False, default=[])

    # Relationship to payments (optional but good for ORM queries)
    payments = relationship("Payment", back_populates="plan")

# --- Example SQL to populate this new structure ---
# (Your SQL from before, now including features)