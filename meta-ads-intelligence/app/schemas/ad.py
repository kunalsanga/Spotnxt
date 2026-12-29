"""Ad schemas."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel


class AdOut(BaseModel):
    id: int
    meta_ad_id: str
    brand_id: int
    campaign_id: int | None = None
    page_id: str | None = None
    page_name: str | None = None
    status: str | None = None
    started_date: date | None = None
    ended_date: date | None = None
    primary_text: str | None = None
    headline: str | None = None
    description: str | None = None
    cta: str | None = None
    landing_url: str | None = None
    landing_domain: str | None = None
    platforms: list[str] | None = None
    languages: list[str] | None = None
    country: str | None = None
    spend_lower: Decimal | None = None
    spend_upper: Decimal | None = None
    impressions_lower: int | None = None
    impressions_upper: int | None = None
    currency: str | None = None
    first_seen_at: datetime | None = None
    last_seen_at: datetime | None = None

    model_config = {"from_attributes": True}