"""Application configuration via environment variables (pydantic-settings)."""
from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All runtime configuration, sourced from environment / .env."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Database
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/meta_ads_intelligence"

    # Meta sources
    meta_access_token: str | None = None
    meta_internal_transport: str = "httpx"  # "httpx" (installed) | "curl_cffi" (requires pip install curl_cffi)
    meta_internal_proxy: str | None = None
    # Which source the API / benchmark uses by default:
    # "internal" | "graph" | "fixture"
    meta_source: str = "internal"

    # ── Rate limiting ────────────────────────────────────────────────
    # Base request rate (requests per second). Conservative by default;
    # the adaptive limiter halves the rate on 429s and RETRY_WAIT jobs
    # pause instead of failing, so higher bases are safe with TASK 6/7.
    requests_per_second: float = Field(default=1.0, gt=0)
    # Minimum rate to drop to under heavy 429 pressure
    min_rate: float = Field(default=0.05, gt=0)
    # Maximum rate to recover to
    max_rate: float = Field(default=2.0, gt=0)
    # Exponential backoff multiplier on 429
    backoff_multiplier: float = Field(default=2.0, gt=1.0)
    # Base cooldown after 429 (seconds)
    cooldown_base: float = Field(default=15.0, ge=0)
    # Maximum cooldown cap (seconds)
    cooldown_max: float = Field(default=300.0, ge=0)
    # Recovery factor: rate * (1/recovery_factor) per success
    recovery_factor: float = Field(default=0.9, gt=0, lt=1.0)
    # Jitter added to per-request intervals (seconds)
    rate_jitter: float = Field(default=0.2, ge=0)
    # Retry-window backoff for rate-limit (RETRY_WAIT) job failures
    rate_limit_backoff_base: float = Field(default=15.0, ge=0)
    rate_limit_backoff_max: float = Field(default=300.0, ge=0)

    # ── Global Meta Controller ────────────────────────────────
    # Separates worker concurrency from Meta API request rate.
    # Workers process brands independently; the controller ensures
    # Meta API requests stay within safe rate limits.
    meta_controller_enabled: bool = Field(default=True, ge=True)
    meta_controller_max_concurrency: int = Field(default=8, ge=1, le=64)
    meta_controller_half_open_probes: int = Field(default=2, ge=1)
    meta_controller_recovery_grace_period: float = Field(default=30.0, ge=0)

    # ── Concurrency ──────────────────────────────────────────────────
    # Maximum concurrent workers for Meta API requests
    max_concurrency: int = Field(default=6, ge=1, le=64)
    # Minimum concurrency under heavy throttling
    min_concurrency: int = Field(default=1, ge=1, le=64)

    # ── HTTP / retry ─────────────────────────────────────────────────
    request_timeout: float = Field(default=30.0, gt=0)
    max_retries: int = Field(default=3, ge=0, le=10)
    retry_base_delay: float = Field(default=2.0, ge=0)
    retry_max_delay: float = Field(default=60.0, ge=0)
    job_max_attempts: int = Field(default=5, ge=1, le=10)
    job_timeout: int = Field(default=600, ge=1)
    meta_session_max_age: int = Field(default=1800, ge=60)
    job_heartbeat_interval: int = Field(default=30, ge=1)
    job_stale_seconds: int = Field(default=300, ge=10)

    # ── Circuit breaker ──────────────────────────────────────────────
    circuit_breaker_fail_threshold: int = Field(default=5, ge=1)
    circuit_breaker_cooldown: float = Field(default=60.0, ge=0)
    circuit_breaker_half_open_probes: int = Field(default=3, ge=1)

    # ── Brand resolution ─────────────────────────────────────────────
    # Minimum confidence score to accept a brand resolution (0.0–1.0)
    brand_resolution_min_confidence: float = Field(default=0.50, ge=0.0, le=1.0)
    # Short names (< this length) require exact match
    brand_resolution_short_name_threshold: int = Field(default=5, ge=1)

    # ── Brand verification (multi-signal) ────────────────────────────
    # Score >= confirm -> CONFIRMED; >= review -> REVIEW; below -> REJECTED
    brand_verification_confirm_threshold: float = Field(default=0.80, ge=0.0, le=1.0)
    brand_verification_review_threshold: float = Field(default=0.50, ge=0.0, le=1.0)
    # Whether REVIEW brands are allowed to proceed into ad collection
    collect_review_brands: bool = True

    # ── D2C qualification ────────────────────────────────────────────
    # Minimum confidence for a D2C classification to be stored
    d2c_min_confidence: float = Field(default=0.50, ge=0.0, le=1.0)

    # ── Database pool ────────────────────────────────────────────────
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=10, ge=0, le=100)

    # Defaults
    country: str = "US"
    page_size: int = Field(default=30, ge=1, le=30)
    max_ads_per_brand: int | None = None

    # ── Media ingestion (completely independent from Meta API pool) ──
    media_enabled: bool = True
    media_max_concurrency: int = Field(default=8, ge=1, le=64)
    media_requests_per_second: float = Field(default=5.0, gt=0)
    media_max_file_size: int = Field(default=20 * 1024 * 1024, ge=1)  # 20 MB
    media_request_timeout: float = Field(default=15.0, gt=0)
    media_max_retries: int = Field(default=3, ge=0, le=10)
    media_cooldown_base: float = Field(default=5.0, ge=0)
    media_cooldown_max: float = Field(default=60.0, ge=0)
    media_storage_dir: str = "media"

    # Logging
    log_level: str = "INFO"
    log_json: bool = True

    @property
    def database_name(self) -> str:
        """Return the database name portion of the URL (used for test DB helpers)."""
        # postgresql+asyncpg://user:pass@host:port/dbname
        return self.database_url.rsplit("/", 1)[-1]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
