"""Ad model - the idempotency anchor (meta_ad_id UNIQUE)."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import AdStatus


class Ad(Base):
    __tablename__ = "ads"
    __table_args__ = (
        # Idempotency: one row per Meta Ad Archive ID.
        Index("uq_ads_meta_ad_id", "meta_ad_id", unique=True),
        Index("ix_ads_brand_id", "brand_id"),
        Index("ix_ads_campaign_id", "campaign_id"),
        Index("ix_ads_started_date", "started_date"),
        Index("ix_ads_landing_domain", "landing_domain"),
        Index("ix_ads_data_source", "data_source"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    meta_ad_id: Mapped[str] = mapped_column(String(64), nullable=False)
    brand_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("brands.id", ondelete="CASCADE"), nullable=False
    )
    campaign_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=True
    )
    page_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    page_name: Mapped[str | None] = mapped_column(String(255), nullable=True)

    status: Mapped[str] = mapped_column(String(20), nullable=False, default=AdStatus.UNKNOWN.value)
    started_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    ended_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    primary_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    headline: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    cta: Mapped[str | None] = mapped_column(String(255), nullable=True)
    landing_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    landing_domain: Mapped[str | None] = mapped_column(String(255), nullable=True)
    image_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    video_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    ad_library_url: Mapped[str | None] = mapped_column(Text, nullable=True)

    platforms: Mapped[list[str] | None] = mapped_column(ARRAY(String(32)), nullable=True)
    languages: Mapped[list[str] | None] = mapped_column(ARRAY(String(16)), nullable=True)
    country: Mapped[str | None] = mapped_column(String(8), nullable=True)

    spend_lower: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    spend_upper: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    impressions_lower: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    impressions_upper: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    currency: Mapped[str | None] = mapped_column(String(8), nullable=True)

    raw_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    data_source: Mapped[str | None] = mapped_column(String(20), nullable=True)
    content_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)

    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    brand = relationship("Brand", back_populates="ads")
    media_assets = relationship("MediaAsset", back_populates="ad")

    def __repr__(self) -> str:  # pragma: no cover - debug aid
        return f"<Ad id={self.id} meta_ad_id={self.meta_ad_id} brand_id={self.brand_id}>"