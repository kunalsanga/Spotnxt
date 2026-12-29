"""Enums used across models."""
from __future__ import annotations

import enum


class JobStatus(str, enum.Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"  # legacy terminal failure (kept for backward compat)
    FAILED_PERMANENT = "FAILED_PERMANENT"  # non-retryable failure
    RETRYING = "RETRYING"  # generic transient failure, waiting for backoff
    RETRY_WAIT = "RETRY_WAIT"  # rate-limit / circuit failure, waiting for cooldown
    CANCELLED = "CANCELLED"
    DEAD = "DEAD"  # attempts exhausted


class CampaignStatus(str, enum.Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class BrandStatus(str, enum.Enum):
    PENDING = "PENDING"
    PROCESSED = "PROCESSED"
    FAILED = "FAILED"


class AdStatus(str, enum.Enum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
    UNKNOWN = "UNKNOWN"


class MediaStatus(str, enum.Enum):
    PENDING = "PENDING"
    DOWNLOADING = "DOWNLOADING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"