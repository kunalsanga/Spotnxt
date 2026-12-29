# schemas/partner/dashboard.py
from pydantic import BaseModel
from typing import Optional, List


class PartnerStatsResponse(BaseModel):
    total_referrals: int
    active_users: int
    paid_users: int
    conversion_rate: str


class PartnerEarningsResponse(BaseModel):
    total_earned: float
    pending_payout: float
    already_paid: float
    this_month: float


class PartnerInfoResponse(BaseModel):
    id: int
    name: str
    email: str
    referral_code: Optional[str] = None
    referral_link: Optional[str] = None
    commission_type: str
    commission_value: float
    commission_duration: str
    partner_type: Optional[str] = None


class PartnerDashboardSummary(BaseModel):
    partner: PartnerInfoResponse
    stats: PartnerStatsResponse
    earnings: PartnerEarningsResponse


class ReferralItem(BaseModel):
    user_id: int
    email: str
    name: str
    signed_up: Optional[str] = None
    is_active: bool
    is_paid: bool
    plan: str
    total_commission: float


class ReferralListResponse(BaseModel):
    referrals: List[ReferralItem]
    pagination: dict


class CommissionItem(BaseModel):
    id: int
    user_email: str
    user_name: str
    payment_amount: float
    commission_type: str
    commission_rate: float
    commission_amount: float
    status: str
    date: Optional[str] = None


class CommissionListResponse(BaseModel):
    commissions: List[CommissionItem]
    pagination: dict


class PayoutItem(BaseModel):
    id: int
    amount: float
    status: str
    payout_method: Optional[str] = None
    requested_at: Optional[str] = None
    processed_at: Optional[str] = None
    transaction_ref: Optional[str] = None
    admin_notes: Optional[str] = None


class PayoutRequestPayload(BaseModel):
    amount: float
    method: str = "bank_transfer"  # "bank_transfer" or "upi"
