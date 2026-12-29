# schemas/promotion.py
from pydantic import BaseModel, Field
from datetime import datetime
from typing import List

# Import the enums from your models
from models.coupon import CouponDiscountType
from models.credits import CreditTransactionType

# --- Coupon Schemas ---

class CouponBase(BaseModel):
    code: str = Field(..., description="The unique coupon code.")
    discount_type: CouponDiscountType
    discount_value: float = Field(..., gt=0, description="The value of the discount (e.g., 20 for 20% or 100 for ₹100).")
    expiry_date: datetime
    is_active: bool = True
    usage_limit: int = Field(..., gt=0, description="Total number of times the coupon can be used.")

class CouponCreate(CouponBase):
    pass

class CouponResponse(CouponBase):
    id: int
    times_used: int

    class Config:
        from_attributes = True # <-- THIS IS THE FIX

class ApplyCouponRequest(BaseModel):
    coupon_code: str
    original_amount: float = Field(..., gt=0, description="The original amount of the purchase before discount.")

class ApplyCouponResponse(BaseModel):
    original_amount: float
    discounted_amount: float
    discount_applied: float
    coupon_code: str

# --- Credit Transaction Schemas ---

class CreditTransactionResponse(BaseModel):
    id: int
    amount: int
    transaction_type: CreditTransactionType
    description: str | None = None
    created_at: datetime

    class Config:
        from_attributes = True # <-- THIS IS THE FIX
