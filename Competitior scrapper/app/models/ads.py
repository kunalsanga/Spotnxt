from sqlalchemy import Column, String, Integer, DateTime
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func
from app.models.base import Base

class AdModel(Base):
    __tablename__ = "ads"

    id = Column(Integer, primary_key=True, index=True)
    meta_ad_id = Column(String, unique=True, index=True)
    brand = Column(String, index=True)
    status = Column(String)
    headline = Column(String, nullable=True)
    primary_text = Column(String, nullable=True)
    description = Column(String, nullable=True)
    cta = Column(String, nullable=True)
    landing_url = Column(String, nullable=True)
    platforms = Column(JSONB, default=[])
    start_date = Column(String, nullable=True)
    image_urls = Column(JSONB, default=[])
    video_urls = Column(JSONB, default=[])
    creative_hash = Column(String, nullable=True, index=True)
    scraped_at = Column(DateTime(timezone=True))
    worker_id = Column(String)
    job_id = Column(String)
    screenshot_path = Column(String, nullable=True)
    html_path = Column(String, nullable=True)
    json_path = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
