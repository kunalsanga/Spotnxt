from pydantic import BaseModel, Field, HttpUrl, EmailStr, field_validator, ConfigDict
from typing import Optional
from email_validator import validate_email, EmailNotValidError

# ==============================================================================
# 1. AUTHENTICATION FLOW MODELS (The "Smart Flow")
# ==============================================================================

class EmailRequest(BaseModel):
    """Step 1: Just check if the user exists."""
    email: EmailStr
    @field_validator("email")
    def validate_email_deliverability(cls, v):
        try:
            # check_deliverability=True checks if "gmail.com" actually exists 
            # and accepts emails (DNS check).
            valid = validate_email(v, check_deliverability=True)
            return valid.email
        except EmailNotValidError as e:
            raise ValueError(str(e))

class SignupComplete(BaseModel):
    """
    Step 2 (For New Users): 
    The user submits the OTP (verification) AND their new password/name 
    at the same time.
    """
    email: EmailStr
    otp_code: str
    password: str = Field(..., min_length=12, description="Password must be at least 12 characters")

class UserLogin(BaseModel):
    """Step 2 (For Existing Users): Standard login with password."""
    email: EmailStr
    password: Optional[str]=None
    otp_code:Optional[str]=None
    request_otp:bool=False

class UserSignup(BaseModel):
    fullName: str
    email: EmailStr
    password: str = Field(..., min_length=8)
    confirmPassword: str = Field(..., min_length=8)

    @field_validator('confirmPassword')
    def passwords_match(cls, v, info):
        if 'password' in info.data and v != info.data['password']:
            raise ValueError('Passwords do not match')
        return v

class ForgotPasswordRequest(BaseModel):
    email: EmailStr

class UserResponse(BaseModel):
    id: int
    name: str = Field(..., serialization_alias="fullName") # Backend maps to fullName in response
    email: str
    role: str
    avatar: Optional[str] = None
    workspaceName: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

# ==============================================================================
# Pydantic Models for User and Account Data
# ==============================================================================

class GoogleUser(BaseModel):
    """Schema for Google user information."""
    email: str
    name: Optional[str] = None
    image: Optional[HttpUrl] = None


class MetaAdAccountCreate(BaseModel):
    """Schema for creating a new Meta Ad Account in the database."""
    user_id: int
    fb_account_id: str
    name: str
    currency: str
    timezone: str
    access_token: str

class AdScoreCreate(BaseModel):
    """Schema for creating a new ad audit score entry."""
    fb_account_id: str
    score: float
    explanation: str
    recommendations: str

# ==============================================================================
# Pydantic Models for API Requests
# ==============================================================================

class GoogleToken(BaseModel):
    """Schema for receiving a Google ID token from the frontend."""
    id_token: str


class AuditRequest(BaseModel):
    """Schema for legacy audit requests (now deprecated)."""
    account_id: str


class TestLoginRequest(BaseModel):
    """
    Schema for the admin-only /auth/impersonate-token endpoint.
    Validates that the input is a proper email format.
    """
    email: EmailStr

# ==============================================================================
# Pydantic Models for API Responses (TokenResponse added here)
# ==============================================================================

class TokenResponse(BaseModel):
    """
    Schema for the response when a user successfully logs in and receives a JWT.
    This is the missing piece that was causing the ImportError.
    """
    access_token: str
    token_type: str = "bearer" # Default to "bearer" as it's the standard
    user: Optional[UserResponse] = None 
    refresh_token: Optional[str] = None



class AdminCreditPayload(BaseModel):
    """
    Defines the request body for the admin endpoint that grants credits.
    """
    user_email: EmailStr
    amount: int
    description: Optional[str] = None