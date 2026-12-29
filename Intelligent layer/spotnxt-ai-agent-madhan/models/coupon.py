# models/coupon.py
import enum
from sqlalchemy import Column, Integer, String, Float, DateTime, Boolean, Enum as SQLAlchemyEnum
from sqlalchemy.sql import func
from db.base import Base
from sqlalchemy.orm import relationship

class CouponDiscountType(str, enum.Enum):
    PERCENTAGE = "PERCENTAGE"
    FIXED_AMOUNT = "FIXED_AMOUNT"

# --- NEW: Enum to restrict coupon to a billing cycle ---
class CouponScope(str, enum.Enum):
    ALL = "ALL"
    MONTHLY = "MONTHLY"
    ANNUAL = "ANNUAL"

class Coupon(Base):
    __tablename__ = "coupons"

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String, unique=True, index=True, nullable=False)
    
    discount_type = Column(
        SQLAlchemyEnum(CouponDiscountType, name="coupondiscounttype", create_type=False),
        nullable=False
    )
    discount_value = Column(Float, nullable=False)
    
    # --- NEW: Scope field ---
    applicable_cycle = Column(
        SQLAlchemyEnum(CouponScope, name="couponscope_enum", create_type=False),
        nullable=False,
        default=CouponScope.ALL
    )
    
    expiry_date = Column(DateTime(timezone=True), nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    
    usage_limit = Column(Integer, nullable=False, default=1)
    times_used = Column(Integer, default=0, nullable=False)
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    # Relationship to payments
    payments = relationship("Payment", back_populates="coupon")