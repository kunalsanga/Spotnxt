from typing import List, Optional, Dict, Any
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


# RAG Intelligence Layer Schemas
class RAGIngestRequest(BaseModel):
    competitor_name: str = Field(..., description="Competitor brand name")
    niche: str = Field(default="General", description="Industry / vertical filter key")
    country_code: str = Field(default="ALL")
    max_ads: int = Field(default=30)
    priority_level: str = Field(default="standard", description="high_priority_rival | standard | low_priority")
    force_retag: bool = Field(default=False, description="Set True to force Vision AI re-tagging on existing ads")


class BatchRAGIngestRequest(BaseModel):
    competitors: List[str] = Field(..., description="List of competitor brand names for batch RAG ingestion")
    niche: str = Field(default="General", description="Industry / vertical filter key")
    country_code: str = Field(default="ALL")
    max_ads: int = Field(default=30)
    priority_level: str = Field(default="standard", description="high_priority_rival | standard | low_priority")
    force_retag: bool = Field(default=False, description="Set True to force Vision AI re-tagging on existing ads")


class RAGRetrieveGenerationRequest(BaseModel):
    niche: Optional[str] = Field(default=None, description="Vertical / niche filter")
    funnel_stage: Optional[str] = Field(default=None, description="TOF | MOF | BOF")
    destination_type: Optional[str] = Field(default=None, description="Website | WhatsApp | Instant Form | App")
    query_text: Optional[str] = Field(default=None, description="Natural language search prompt for similarity matching")
    top_k: int = Field(default=5, description="Number of winning structural pattern matches to return")


class RAGRefreshConfigRequest(BaseModel):
    competitor_id: str
    priority_level: str = Field(default="standard", description="high_priority_rival | standard | low_priority")
    niche_type: str = Field(default="dtc_ecommerce", description="dtc_ecommerce | b2b_high_ticket | local_services")
    refresh_interval_days: Optional[int] = Field(default=None, description="Override refresh interval in days")


# ======================================================
# Intelligence Layer Schemas
# ======================================================

class BrandIntelligenceResponse(BaseModel):
    brand: str
    resolution: Optional[Dict[str, Any]] = None
    active_ads: int = 0
    unique_creatives: int = 0
    high_signal_creatives: int = 0
    platforms: List[str] = []
    platform_count: int = 0
    average_days_running: float = 0.0
    longest_running_ad_days: int = 0
    available_targeting: Optional[Dict[str, Any]] = None
    actual_spend_available: bool = False
    top_creative: Optional[Dict[str, Any]] = None


class AdIntelligenceItem(BaseModel):
    ad_id: str
    page_name: Optional[str] = None
    primary_text: Optional[str] = None
    headline: Optional[str] = None
    cta: Optional[str] = None
    landing_url: Optional[str] = None
    media_type: Optional[str] = None
    image_url: Optional[str] = None
    video_url: Optional[str] = None
    start_date: Optional[str] = None
    days_running: Optional[int] = None
    platforms: Optional[List[str]] = None
    creative_id: Optional[str] = None
    creative_reuse_count: Optional[int] = None
    high_signal_score: Optional[int] = None
    signal_reasons: Optional[List[str]] = None
    high_signal_creative: Optional[bool] = None
    actual_spend: Optional[str] = None
    estimated_spend: Optional[float] = None
    ad_library_url: Optional[str] = None


class CreativeAnalysisItem(BaseModel):
    creative_id: str
    reuse_count: int
    ad_ids: Optional[List[str]] = None
    media_type: Optional[str] = None
    media_url: Optional[str] = None
    is_high_signal: bool = False
    first_seen: Optional[str] = None
    last_seen: Optional[str] = None


class BrandSummaryRequest(BaseModel):
    brand: str
    niche: str = Field(default="fintech_lending")
    country_code: str = Field(default="IN")
    max_ads: int = Field(default=50)
    force_retag: bool = Field(default=False)


class CSVExportItem(BaseModel):
    brand: str
    page_name: Optional[str] = None
    page_id: Optional[str] = None
    meta_ad_id: str
    ad_library_url: Optional[str] = None
    primary_text: Optional[str] = None
    headline: Optional[str] = None
    description: Optional[str] = None
    cta: Optional[str] = None
    landing_url: Optional[str] = None
    start_date: Optional[str] = None
    days_running: Optional[int] = None
    platforms: Optional[str] = None
    platform_count: Optional[int] = None
    creative_id: Optional[str] = None
    creative_reuse_count: Optional[int] = None
    advertiser_active_ad_count: Optional[int] = None
    actual_spend: Optional[str] = None
    actual_reach: Optional[str] = None
    estimated_spend: Optional[float] = None
    estimated_reach: Optional[float] = None
    estimation_method: Optional[str] = None
    high_signal_score: Optional[int] = None
    signal_reasons: Optional[str] = None


# ======================================================
# Brand-Level Intelligence Summary Schemas
# ======================================================

class BrandSummaryTopAdItem(BaseModel):
    """One entry in a brand summary's top/high-signal ad snapshot."""
    rank: int
    ad_id: str
    creative_id: Optional[str] = None
    page_name: Optional[str] = None
    headline: Optional[str] = None
    primary_text: Optional[str] = None
    cta_type: Optional[str] = None
    landing_url: Optional[str] = None
    media_type: Optional[str] = None
    image_url: Optional[str] = None
    video_url: Optional[str] = None
    start_date: Optional[str] = None
    days_running: Optional[int] = None
    platforms: Optional[List[str]] = None
    creative_reuse_count: Optional[int] = None
    high_signal_score: int = 0
    high_signal_creative: bool = False
    estimated_spend: Optional[float] = None
    actual_spend: Optional[str] = None  # Meta-reported range string; never summed into estimates
    ad_library_url: Optional[str] = None
    signal_note: Optional[str] = None


class BrandIntelligenceSummary(BaseModel):
    """Stored brand-level intelligence summary (brand_intelligence table row)."""
    brand: str
    niche: Optional[str] = None
    country_code: Optional[str] = None
    total_collected_ads: int = Field(
        default=0,
        description="All ads ever scraped/collected for the brand (active + inactive)",
    )
    active_ads: int = Field(
        default=0,
        description="Ads the source confirms are CURRENTLY RUNNING (end-date/status aware; not COUNT(*))",
    )
    inactive_ads: int = Field(
        default=0,
        description="Collected ads not currently running (expired end_date or inactive status)",
    )
    unique_creatives: int = 0
    estimated_total_spend: Optional[float] = None
    estimated_spend_ads_counted: int = 0
    actual_spend_ads_count: int = 0
    actual_spend_available: bool = False
    avg_days_running: Optional[float] = None
    max_days_running: Optional[int] = None
    avg_high_signal_score: Optional[float] = None
    max_high_signal_score: Optional[int] = None
    high_signal_ads_count: int = 0
    top_ads_count: int = 0
    top_ads: List[BrandSummaryTopAdItem] = []
    platforms: Optional[List[str]] = None
    last_collection_at: Optional[str] = None
    updated_at: Optional[str] = None


class BrandSummariesResponse(BaseModel):
    count: int
    summaries: List[BrandIntelligenceSummary]
