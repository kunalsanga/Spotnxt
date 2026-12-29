# schemas/user.py
from pydantic import BaseModel, EmailStr, Field
from typing import Optional, List
from datetime import datetime
from schemas.meta.promotion import CreditTransactionResponse # Import from the new schema file

# --- Existing User Schemas (assuming you have these) ---
class UserBase(BaseModel):
    email: EmailStr
    full_name: Optional[str] = None

class UserCreate(UserBase):
    password: str # Assuming password-based signup
    # --- START OF CHANGE ---
    # Add optional referral_code to the signup request
    referral_code: Optional[str] = Field(None, description="The referral code from another user.")
    # --- END OF CHANGE ---

class UserOAuthCreate(UserBase):
    oauth_provider: str
    oauth_id: str
    image: Optional[str] = None
    # --- START OF CHANGE ---
    referral_code: Optional[str] = Field(None, description="The referral code from another user.")
    # --- END OF CHANGE ---

# --- Updated User Response Schema ---
class UserResponse(UserBase):
    id: int
    is_active: bool
    is_admin: bool
    is_premium: bool
    
    is_trial: bool
    trial_end: Optional[datetime]
    
    credits: int = Field(..., description="The user's current credit balance.")
    referral_code: Optional[str] = Field(None, description="The user's unique referral code to share.")
    default_ad_account_id: Optional[str] = Field(None, description="The user's default ad account ID (fb_account_id).")
    # --- FIX: Add the missing subscription fields ---
    # These must be Optional because they can be NULL in the database for non-subscribed users.
    subscription_active: Optional[bool] = False
    subscription_plan: Optional[str] = None
    subscription_expiry: Optional[datetime] = None

    class Config:
        from_attributes = True # <-- THIS IS THE FIX


# --- New User Profile Schema ---
class UserProfileResponse(UserResponse):
    # This can be expanded to include more details, like credit history
    credit_transactions: List[CreditTransactionResponse] = []


class UserSetDefaultAccount(BaseModel):
    account_id: str = Field(..., description="The ad account ID (fb_account_id) to set as default.")