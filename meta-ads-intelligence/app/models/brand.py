"""Brand (advertiser page) model."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Float, Index, Integer, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import BrandStatus


class Brand(Base):
    __tablename__ = "brands"
    __table_args__ = (
        Index("ix_brands_page_id", "page_id"),  # Non-unique: multiple brand aliases can share one Meta page
        Index("ix_brands_status", "status"),
        Index("ix_brands_last_scraped_at", "last_scraped_at"),
        Index("ix_brands_normalized_name", "normalized_name"),
        Index("ix_brands_data_source", "data_source"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    normalized_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    page_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    page_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    page_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    country: Mapped[str | None] = mapped_column(String(8), nullable=True)
    category: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=BrandStatus.PENDING.value
    )
    resolution_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    resolution_error: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    resolution_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    resolution_reason: Mapped[str | None] = mapped_column(String(512), nullable=True)
    # Multi-signal verification result (CONFIRMED / REVIEW / REJECTED)
    brand_verification_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    brand_match_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    brand_verification_reason: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    brand_verification_candidates: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # D2C / consumer-brand qualification
    d2c_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    d2c_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    d2c_reason: Mapped[str | None] = mapped_column(String(512), nullable=True)
    # Collection outcome classification (ZERO_ADS, NOT_FOUND, RATE_LIMITED, ...)
    outcome: Mapped[str | None] = mapped_column(String(32), nullable=True)
    data_source: Mapped[str | None] = mapped_column(String(20), nullable=True)
    ads_found: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_scraped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_scrape_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    ads = relationship("Ad", back_populates="brand")

    def __repr__(self) -> str:  # pragma: no cover - debug aid
        return f"<Brand id={self.id} name={self.name!r} page_id={self.page_id}>"