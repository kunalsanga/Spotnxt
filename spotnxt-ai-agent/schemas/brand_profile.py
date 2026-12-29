from pydantic import BaseModel, Field, validator
from typing import List, Optional
from uuid import UUID
from datetime import datetime

class BrandProfileBase(BaseModel):
    name: str = Field(..., max_length=100)
    description: Optional[str] = Field(None, max_length=500)
    logo_url: Optional[str] = None
    primary_font: str = "Inter"
    secondary_font: str = "Inter"
    colors: List[str] = Field(..., min_length=1, max_length=5)
    adjectives: List[str] = Field(..., min_length=1, max_length=4)
    market_positioning: Optional[str] = Field(None, max_length=1000)
    contact_info: Optional[str] = Field(None, max_length=255)


    @validator("colors")
    def validate_hex_colors(cls, colors):
        for color in colors:
            if not color.startswith("#") or len(color) not in [4, 7, 9]:
                raise ValueError("Invalid hex color format.")
        return colors

    @validator("adjectives")
    def validate_uppercase_adjectives(cls, adjectives):
        return [adj.upper() for adj in adjectives]

class BrandProfileCreate(BrandProfileBase):
    pass

class BrandProfileUpdate(BrandProfileBase):
    # Full replacement required by spec
    pass

class BrandProfileResponse(BaseModel):
    id: UUID
    name: str
    initial: str
    logoUrl: Optional[str] = None
    description: Optional[str] = None
    fonts: str
    colors: List[str]
    adjectives: List[str]
    marketPositioning: Optional[str] = None
    contactInfo: Optional[str] = None


    campaigns: int = 0
    lastUsed: str = "Created just now"
    createdAt: datetime

    class Config:
        from_attributes = True
