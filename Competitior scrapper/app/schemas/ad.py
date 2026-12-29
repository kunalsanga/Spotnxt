from pydantic import BaseModel
from typing import Optional, List
from datetime import datetime

class Ad(BaseModel):
    meta_ad_id: str
    brand: str
    status: str
    headline: Optional[str] = None
    primary_text: Optional[str] = None
    description: Optional[str] = None
    cta: Optional[str] = None
    landing_url: Optional[str] = None
    platforms: List[str] = []
    start_date: Optional[str] = None
    image_urls: List[str] = []
    video_urls: List[str] = []
    creative_hash: Optional[str] = None
    scraped_at: datetime
    worker_id: str
    job_id: str
    screenshot_path: Optional[str] = None
    html_path: Optional[str] = None
    json_path: Optional[str] = None
