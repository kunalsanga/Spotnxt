# schemas/partner/auth.py
from pydantic import BaseModel, EmailStr, ConfigDict
from typing import Optional


class PartnerLogin(BaseModel):
    email: EmailStr
    password: str


class PartnerChangePassword(BaseModel):
    current_password: str
    new_password: str


class PartnerProfileUpdate(BaseModel):
    name: Optional[str] = None
    phone: Optional[str] = None
    company_name: Optional[str] = None
    bank_account_name: Optional[str] = None
    bank_account_number: Optional[str] = None
    bank_ifsc: Optional[str] = None
    upi_id: Optional[str] = None


class PartnerProfileResponse(BaseModel):
    id: int
    name: str
    email: str
    phone: Optional[str] = None
    company_name: Optional[str] = None
    partner_type: Optional[str] = None
    referral_code: Optional[str] = None
    referral_link: Optional[str] = None
    commission_type: str
    commission_value: float
    commission_duration: str
    bank_account_name: Optional[str] = None
    bank_account_number: Optional[str] = None
    bank_ifsc: Optional[str] = None
    upi_id: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class PartnerTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    partner: PartnerProfileResponse
