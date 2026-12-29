"""ORM models. Importing this package registers all tables on Base.metadata."""
from app.models.ad import Ad
from app.models.brand import Brand
from app.models.campaign import Campaign
from app.models.enums import (
    AdStatus,
    BrandStatus,
    CampaignStatus,
    JobStatus,
    MediaStatus,
)
from app.models.media_asset import MediaAsset
from app.models.scrape_job import ScrapeJob

__all__ = [
    "Ad",
    "Brand",
    "Campaign",
    "MediaAsset",
    "ScrapeJob",
    "AdStatus",
    "BrandStatus",
    "CampaignStatus",
    "JobStatus",
    "MediaStatus",
]