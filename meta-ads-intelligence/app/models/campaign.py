"""Campaign (a scrape run over a set of brands) model."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, Integer, Numeric, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import CampaignStatus


class Campaign(Base):
    __tablename__ = "campaigns"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    country: Mapped[str | None] = mapped_column(String(8), nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=CampaignStatus.PENDING.value
    )
    budget_usd: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    total_brands: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completed_brands: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_brands: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_ads: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    stats: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    jobs = relationship("ScrapeJob", back_populates="campaign")

    def __repr__(self) -> str:  # pragma: no cover - debug aid
        return f"<Campaign id={self.id} name={self.name!r}>"