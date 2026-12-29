"""MediaAsset model — tracks every media item (image/thumbnail) for an ad.

SHA-256 of the downloaded bytes provides exact-content deduplication.
``phash`` is reserved for Phase 3B perceptual hashing (nullable for now).

Idempotency: (ad_id, source_url) is unique — downloading the same ad
twice never creates duplicate media_asset rows.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import MediaStatus


class MediaAsset(Base):
    __tablename__ = "creative_media"
    __table_args__ = (
        UniqueConstraint("ad_id", "source_url", name="uq_media_ad_source"),
        Index("ix_media_ad_id", "ad_id"),
        Index("ix_media_sha256", "sha256"),
        Index("ix_media_download_status", "download_status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ad_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("ads.id", ondelete="CASCADE"), nullable=False
    )
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    media_type: Mapped[str] = mapped_column(String(32), nullable=False)  # image | thumbnail

    # Storage
    storage_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    file_size: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Hashes
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    phash: Mapped[str | None] = mapped_column(String(64), nullable=True)  # Phase 3B

    # Lifecycle
    download_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=MediaStatus.PENDING.value
    )
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    ad = relationship("Ad", back_populates="media_assets")

    def __repr__(self) -> str:  # pragma: no cover - debug aid
        return (
            f"<MediaAsset id={self.id} ad_id={self.ad_id} "
            f"type={self.media_type} status={self.download_status}>"
        )
