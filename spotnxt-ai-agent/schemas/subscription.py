from pydantic import BaseModel, Field
from datetime import datetime
from typing import Optional

# =================================================================
# Subscription Details for the Frontend
# =================================================================

class SubscriptionDetailsResponse(BaseModel):
    """
    Defines the shape of the subscription data sent to the Next.js client.
    """
    planName: str = Field(..., example="Pro Monthly")
    price: float = Field(..., example=4999.00)
    currency: str = Field(..., example="INR")
    renewsOn: datetime = Field(..., example="2025-10-11T14:30:00Z")
    isActive: bool = Field(..., example=True)

    class Config:
        from_attributes = True


# =================================================================
# Subscription Cancellation Response
# =================================================================

class CancelSubscriptionResponse(BaseModel):
    """
    Defines the response for the subscription cancellation endpoint.
    """
    status: str = Field(..., example="success")
    message: str = Field(..., example="Your subscription has been cancelled.")

# =================================================================
# Subscription Upgrade Response (NEW)
# =================================================================

class UpgradeSubscriptionResponse(BaseModel):
    """
    Defines the response for the successful subscription upgrade.
    """
    status: str = Field(..., example="success")
    message: str = Field(..., example="Successfully upgraded to the annual plan.")
    newExpiryDate: datetime = Field(..., example="2026-09-11T14:30:00Z")




# schemas/subscription.py
from pydantic import BaseModel, Field
from datetime import datetime
from typing import Optional, List
# Import your enums from models
from models.subscription import BillingCycle, PlanTier


class PlanDetails(BaseModel):
    """Data for a single plan card on the pricing page."""
    id: int
    tier: PlanTier
    billing_cycle: BillingCycle
    name: str
    price: float
    currency: str
    credits_included: int
    duration_days: int
    annual_savings: float
    features: List[str]

    class Config:
        from_attributes = True

class AllPlansResponse(BaseModel):
    """The complete structure for the pricing page."""
    monthly_plans: List[PlanDetails]
    annual_plans: List[PlanDetails]