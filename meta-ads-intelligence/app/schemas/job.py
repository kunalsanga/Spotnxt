"""Scrape job schemas."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class JobOut(BaseModel):
    id: int
    campaign_id: int
    brand_id: int
    status: str
    attempts: int
    max_attempts: int
    started_at: datetime | None = None
    completed_at: datetime | None = None
    next_retry_at: datetime | None = None
    last_error: str | None = None
    ads_found: int
    duration_ms: int | None = None

    model_config = {"from_attributes": True}