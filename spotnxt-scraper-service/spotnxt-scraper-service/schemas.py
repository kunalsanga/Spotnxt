from typing import List, Optional
from pydantic import BaseModel, Field


class ScrapeRequest(BaseModel):
    competitor_name: str = Field(..., description="Target advertiser/competitor brand name")
    country_code: str = Field(default="ALL", description="Meta Ad Library country code (e.g. ALL, US, IN)")
    max_ads: int = Field(default=10, description="Max ad cards to extract")


class BatchScrapeRequest(BaseModel):
    competitors: List[str] = Field(..., description="List of competitor brand names to scrape")
    country_code: str = Field(default="ALL", description="Meta Ad Library country code")
    max_ads_per_competitor: int = Field(default=10)


class CompetitorAdItem(BaseModel):
    competitor_name: str
    ad_id: Optional[str] = None
    primary_text: str = ""
    headline: str = ""
    description: str = ""
    format: str = "image"
    run_days: int = 1
    first_seen: str = ""
    cta_button_text: str = "Learn more"
    permanent_url: Optional[str] = None
    original_url: Optional[str] = None
    ad_rank: int = 1


class ScrapeResponse(BaseModel):
    competitor_name: str
    country_code: str
    status: str
    ads_count: int
    creatives: List[CompetitorAdItem]
    scraped_at: str
    error_message: Optional[str] = None


class BatchScrapeResponse(BaseModel):
    total_competitors: int
    successful_scrapes: int
    results: List[ScrapeResponse]
