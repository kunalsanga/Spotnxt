"""Campaign schemas."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field


class CampaignCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    country: str | None = Field(default=None, max_length=8)
    budget_usd: Decimal | None = None


class CampaignOut(BaseModel):
    id: int
    name: str
    country: str | None = None
    status: str
    budget_usd: Decimal | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    stats: dict | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class CampaignStats(BaseModel):
    campaign_id: int
    brands_total: int
    brands_processed: int
    brands_pending: int
    brands_failed: int
    brands_dead: int
    ads_collected: int
    success_rate: float
    avg_job_duration_ms: int | None = None
    status: str