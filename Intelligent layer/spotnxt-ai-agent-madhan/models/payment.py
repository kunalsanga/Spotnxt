# models/payment.py
from db.base import Base
from sqlalchemy import Column, Integer, String, DateTime, Float, ForeignKey, Enum as SQLAlchemyEnum
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
import enum

class PaymentStatus(str, enum.Enum):
    PENDING = "pending"
    SUCCESS = "success"
    FAILED = "failed"

class Payment(Base):
    __tablename__ = "payments"
    
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    subscription_plan_id = Column(Integer, ForeignKey("subscription_plans.id"), nullable=False)
    
    # --- New Discount Tracking ---
    coupon_id = Column(Integer, ForeignKey("coupons.id"), nullable=True)
    
    original_amount = Column(Float, nullable=False) # The plan's full price
    amount_discounted = Column(Float, default=0, nullable=False)
    
    # --- Final Amount ---
    # This is the amount sent to the payment gateway (original_amount - amount_discounted)
    amount = Column(Float, nullable=False) 
    
    status = Column(SQLAlchemyEnum(PaymentStatus, name="paymentstatus_enum", create_type=False), default=PaymentStatus.PENDING)
    
    payment_provider = Column(String, default="Worldline")
    provider_transaction_id = Column(String, unique=True, index=True) # The 'txn_id'
    gid = Column(String, unique=True, index=True, nullable=True) # PayGlocal global ID
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    # --- Relationships ---
    user = relationship("User")
    plan = relationship("SubscriptionPlan", back_populates="payments")
    coupon = relationship("Coupon", back_populates="payments")
    logs = relationship("PaymentLog", back_populates="payment")