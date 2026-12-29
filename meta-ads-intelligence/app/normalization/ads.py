"""Normalized internal ad schema.

The rest of the application consumes :class:`NormalizedAd` only. Raw
Meta responses are mapped into this shape by the normalizers; if Meta
changes field names, only the normalizer + source change.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import BaseModel, Field


class SpendRange(BaseModel):
    lower: float | None = None
    upper: float | None = None
    currency: str | None = None


class ImpressionRange(BaseModel):
    lower: int | None = None
    upper: int | None = None


class NormalizedAd(BaseModel):
    """Stable, source-agnostic representation of one Meta ad."""

    meta_ad_id: str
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
    platforms: list[str] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list)
    country: str | None = None
    media_type: str | None = None
    image_urls: list[str] = Field(default_factory=list)
    video_url: str | None = None
    spend: SpendRange | None = None
    impressions: ImpressionRange | None = None
    raw_data: dict[str, Any] | None = None

    @property
    def spend_lower(self) -> float | None:
        return self.spend.lower if self.spend else None

    @property
    def spend_upper(self) -> float | None:
        return self.spend.upper if self.spend else None

    @property
    def impressions_lower(self) -> int | None:
        return self.impressions.lower if self.impressions else None

    @property
    def impressions_upper(self) -> int | None:
        return self.impressions.upper if self.impressions else None

    @property
    def currency(self) -> str | None:
        return self.spend.currency if self.spend else None