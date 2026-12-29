from pydantic import BaseModel, EmailStr, Field, ConfigDict
from typing import Optional
from models.admin import AdminRole

class AdminLogin(BaseModel):
    email: EmailStr
    password: str

class AdminInvite(BaseModel):
    email: EmailStr
    fullName: str
    role: AdminRole

class AdminResponse(BaseModel):
    id: int
    email: EmailStr
    name: Optional[str] = Field(None, serialization_alias="full_name")
    role: AdminRole
    
    model_config = ConfigDict(from_attributes=True)

class AdminTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    admin: AdminResponse
