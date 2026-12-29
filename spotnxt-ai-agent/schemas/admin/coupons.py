# schemas/admin/coupons.py
from pydantic import BaseModel, Field, ConfigDict
from typing import Optional, List
from datetime import datetime
from enum import Enum


# --- Enums (mirror model enums for Pydantic) ---

class DiscountTypeEnum(str, Enum):
    PERCENTAGE = "PERCENTAGE"
    FIXED_AMOUNT = "FIXED_AMOUNT"

class CouponScopeEnum(str, Enum):
    ALL = "ALL"
    MONTHLY = "MONTHLY"
    ANNUAL = "ANNUAL"


# --- Request Schemas ---

class CreateCouponRequest(BaseModel):
    """Admin manually creates a coupon with a chosen code."""
    code: str = Field(..., min_length=3, max_length=30, description="Coupon code, e.g. LAUNCH50")
    discount_type: DiscountTypeEnum
    discount_value: float = Field(..., gt=0, description="Percentage value or fixed INR amount")
    applicable_cycle: CouponScopeEnum = CouponScopeEnum.ALL
    expiry_date: datetime = Field(..., description="ISO datetime when coupon expires")
    usage_limit: int = Field(..., ge=1, description="Max number of total redemptions, e.g. 10")


class UpdateCouponRequest(BaseModel):
    """Partial update — only provided fields are changed."""
    is_active: Optional[bool] = None
    usage_limit: Optional[int] = Field(None, ge=1)
    expiry_date: Optional[datetime] = None
    applicable_cycle: Optional[CouponScopeEnum] = None


# --- Response Schemas ---

class CouponResponse(BaseModel):
    id: int
    code: str
    discount_type: str
    discount_value: float
    applicable_cycle: str
    expiry_date: datetime
    is_active: bool
    usage_limit: int
    times_used: int
    remaining_uses: int
    is_expired: bool
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class CouponUsageDetailResponse(BaseModel):
    user_id: int
    user_email: str
    user_name: Optional[str] = None
    payment_id: int
    amount_discounted: float
    final_amount_paid: float
    used_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class CouponDetailResponse(BaseModel):
    """Single coupon with its usage history."""
    coupon: CouponResponse
    usages: List[CouponUsageDetailResponse]


# --- Analytics Schemas ---

class CouponAnalyticsItem(BaseModel):
    """Per-coupon performance metrics."""
    id: int
    code: str
    discount_type: str
    discount_value: float
    usage_limit: int
    times_used: int
    is_active: bool
    is_expired: bool
    total_revenue: float          # Sum of final amounts from successful coupon payments
    total_discount_given: float   # Sum of discounts from successful coupon payments


class CouponAnalyticsSummary(BaseModel):
    """Dashboard-level coupon analytics."""
    total_coupons: int
    active_coupons: int
    expired_coupons: int
    total_redemptions: int
    total_revenue_with_coupons: float
    total_discount_given: float
    coupons: List[CouponAnalyticsItem]
