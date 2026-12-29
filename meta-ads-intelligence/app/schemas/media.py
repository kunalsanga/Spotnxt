"""Media-related schemas."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class MediaAssetOut(BaseModel):
    id: int
    ad_id: int
    source_url: str
    media_type: str
    storage_key: str | None = None
    mime_type: str | None = None
    file_size: int | None = None
    width: int | None = None
    height: int | None = None
    sha256: str | None = None
    download_status: str
    http_status: int | None = None
    error_message: str | None = None
    attempt_count: int
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class BrandMediaStats(BaseModel):
    brand_id: int
    total_ads: int
    total_media_urls: int
    media_completed: int
    media_failed: int
    media_pending: int
    media_downloading: int
    unique_sha256: int
    total_bytes: int
