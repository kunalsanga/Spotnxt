# schemas/payment.py
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any

# =================================================================
# Coupon Validation (Pre-Checkout)
# =================================================================

class ValidateCouponRequest(BaseModel):
    """
    Request body for the frontend to check a coupon's validity
    on the checkout page BEFORE starting the payment.
    """
    plan_id: int = Field(..., description="The ID of the SubscriptionPlan the user is on.")
    coupon_code: str = Field(..., description="The coupon code to validate.")

class ValidateCouponResponse(BaseModel):
    """
    Response body telling the frontend if the coupon is valid
    and what the new price is.
    """
    is_valid: bool = Field(..., description="Whether the coupon can be applied.")
    message: str = Field(..., description="A success or error message for the user.")
    original_amount: float = Field(..., description="The plan's original price.")
    discount_applied: float = Field(..., description="The value of the discount.")
    final_amount: float = Field(..., description="The final price after the discount.")

# =================================================================
# Payment Initiation (Starting the Transaction)
# =================================================================

class InitiatePaymentRequest(BaseModel):
    """
    Request body for the frontend to *start* the actual payment.
    This is called when the user clicks 'Pay Now'.
    """
    plan_id: int = Field(..., description="The ID of the plan to purchase.")
    coupon_code: Optional[str] = Field(None, description="The (optional) coupon code to apply.")

class InitiatePaymentResponse(BaseModel):
    """
    Response body that contains the JSON payload needed by the
    Worldline JavaScript SDK to open the payment modal.
    """
    worldline_request_json: Dict[str, Any] = Field(..., description="The complete JSON payload for the Worldline SDK.")
    payment_id: int = Field(..., description="Our internal Payment record ID for logging.")

    class Config:
        from_attributes = True

# =================================================================
# PayGlocal (International Payments)
# =================================================================

class PayGlocalInitiateRequest(BaseModel):
    """Request body for initiating an international payment via PayGlocal."""
    plan_id: int = Field(..., description="The ID of the plan to purchase.")
    coupon_code: Optional[str] = Field(None, description="Optional coupon code.")
    country_code: str = Field(..., description="ISO Alpha-2 country code (e.g., 'US', 'GB').")
    currency_code: str = Field("USD", description="ISO currency code (default: USD).")

class PayGlocalInitiateResponse(BaseModel):
    """
    Response containing the PayGlocal redirect URL.
    Frontend should redirect the user to this URL.
    """
    redirect_url: str = Field(..., description="PayGlocal hosted payment page URL.")
    payment_id: int = Field(..., description="Internal Payment record ID.")
    gid: Optional[str] = Field(None, description="PayGlocal global transaction ID.")