from pydantic import BaseModel, EmailStr
from typing import Optional

class AdminCreditPayload(BaseModel):
    user_email: EmailStr
    amount: int
    description: Optional[str] = None


class CreditAdjustmentPayload(BaseModel):
    user_email: EmailStr
    amount: int
