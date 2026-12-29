"""Brand schemas."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class BrandIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    page_id: str | None = None
    country: str | None = None
    category: str | None = None


class BrandOut(BaseModel):
    id: int
    name: str
    page_id: str | None = None
    page_url: str | None = None
    country: str | None = None
    category: str | None = None
    status: str
    ads_found: int
    last_scraped_at: datetime | None = None
    last_error: str | None = None
    resolution_status: str | None = None
    resolution_score: float | None = None
    resolution_reason: str | None = None
    brand_verification_status: str | None = None
    brand_match_confidence: float | None = None
    brand_verification_reason: str | None = None
    d2c_status: str | None = None
    d2c_confidence: float | None = None
    d2c_reason: str | None = None
    outcome: str | None = None
    data_source: str | None = None

    model_config = {"from_attributes": True}


class BrandsIn(BaseModel):
    brands: list[BrandIn] = Field(min_length=1, max_length=5000)