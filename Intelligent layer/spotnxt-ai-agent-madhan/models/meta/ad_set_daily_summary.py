from sqlalchemy import (
    Column,
    Integer,
    Date,
    ForeignKey,
    UniqueConstraint,
    Float
)
from sqlalchemy.orm import relationship
from sqlalchemy.types import Numeric
from db.base import Base

class AdSetDailySummary(Base):
    __tablename__ = "ad_set_daily_summary"

    id = Column(Integer, primary_key=True, index=True)
    ad_set_id = Column(Integer, ForeignKey("meta_ad_sets.id"), nullable=False, index=True)
    date = Column(Date, nullable=False, index=True)

    # Core metrics
    spend = Column(Numeric(10, 2), default=0)
    impressions = Column(Integer, default=0)
    clicks = Column(Integer, default=0)
    reach = Column(Integer, default=0)
    conversions = Column(Integer, default=0)
    revenue = Column(Numeric(10, 2), default=0)

    # Calculated metrics
    ctr = Column(Float, default=0.0)
    cpc = Column(Numeric(10, 2), default=0)
    cpm = Column(Numeric(10, 2), default=0)
    cpa = Column(Numeric(10, 2), default=0)
    roas = Column(Float, default=0.0)
    frequency = Column(Float, default=0.0)

    ad_set = relationship("MetaAdSet", back_populates="daily_summaries")

    __table_args__ = (
        UniqueConstraint("ad_set_id", "date", name="_adset_date_uc"),
    )
