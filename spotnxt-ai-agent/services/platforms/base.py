# services/platforms/base.py
"""
Abstract base class (interface) that every ad platform adapter must implement.
This is the "contract" — if a platform adapter fills in all these methods,
it will work seamlessly with SpotNXT's analysis tools, rules engine, and AI agent.

Supported platforms: Meta (Facebook/Instagram), Google Ads, future: TikTok, LinkedIn, etc.
"""

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional
from dataclasses import dataclass, field


# =========================================================
# UNIVERSAL DATA MODELS
# These are the normalized shapes that ALL analysis tools expect.
# Platform adapters convert their raw API data into these structures.
# =========================================================

@dataclass
class NormalizedDailySummary:
    """One day of performance metrics — same shape regardless of platform."""
    date: str                       # "2026-05-01"
    spend: float = 0.0              # Total money spent
    impressions: int = 0            # Times the ad was shown
    clicks: int = 0                 # Times the ad was clicked
    reach: int = 0                  # Unique people who saw the ad (Meta-specific, 0 for Google)
    conversions: float = 0.0        # Conversion events (Google allows fractional)
    conversion_value: float = 0.0   # Revenue from conversions
    ctr: float = 0.0                # Click-through rate (%)
    cpc: float = 0.0                # Cost per click
    cpm: float = 0.0                # Cost per 1000 impressions
    frequency: float = 0.0          # Avg times one person saw the ad (Meta-specific)
    roas: float = 0.0               # Return on ad spend
    cpa: float = 0.0                # Cost per acquisition/conversion

    # Google-specific (will be 0/None for Meta)
    quality_score: Optional[float] = None
    search_impression_share: Optional[float] = None


@dataclass
class NormalizedAd:
    """A single ad — universal shape."""
    id: str                         # Platform-specific ad ID
    name: str = ""
    status: str = ""                # ACTIVE / PAUSED / REMOVED (or Meta equivalents)
    platform: str = ""              # "meta" or "google"

    # Creative content
    ad_type: str = ""               # Meta: IMAGE/VIDEO/CAROUSEL | Google: RESPONSIVE_SEARCH_AD/DISPLAY_AD
    headlines: List[str] = field(default_factory=list)       # Google: multiple headlines | Meta: single headline
    descriptions: List[str] = field(default_factory=list)    # Google: multiple descriptions | Meta: single body text
    image_url: Optional[str] = None
    video_url: Optional[str] = None
    final_url: Optional[str] = None                         # Landing page URL

    daily_summaries: List[NormalizedDailySummary] = field(default_factory=list)
    audience_demographics: Dict[str, Any] = field(default_factory=dict)


@dataclass
class NormalizedAdGroup:
    """
    An ad group — Google calls it "Ad Group", Meta calls it "Ad Set".
    We normalize to "ad_group" as the universal term.
    """
    id: str
    name: str = ""
    status: str = ""
    platform: str = ""

    # Targeting / Budget
    daily_budget: Optional[float] = None        # Meta sets budget here; Google at campaign level
    bid_amount: Optional[float] = None          # CPC bid
    targeting: Dict[str, Any] = field(default_factory=dict)

    ads: List[NormalizedAd] = field(default_factory=list)
    daily_summaries: List[NormalizedDailySummary] = field(default_factory=list)
    audience_demographics: Dict[str, Any] = field(default_factory=dict)


@dataclass
class NormalizedCampaign:
    """A campaign — universal shape that works for both Meta and Google."""
    id: str
    name: str = ""
    status: str = ""                    # ACTIVE / PAUSED
    platform: str = ""                  # "meta" or "google"
    objective: str = ""                 # AWARENESS / CONSIDERATION / CONVERSION (normalized)

    # Campaign-level settings
    campaign_type: str = ""             # Meta: objective | Google: SEARCH/DISPLAY/VIDEO/PERFORMANCE_MAX
    daily_budget: Optional[float] = None
    lifetime_budget: Optional[float] = None
    bidding_strategy: str = ""          # Google: MAXIMIZE_CLICKS, TARGET_CPA, etc.

    start_time: Optional[str] = None
    end_time: Optional[str] = None

    ad_groups: List[NormalizedAdGroup] = field(default_factory=list)
    daily_summaries: List[NormalizedDailySummary] = field(default_factory=list)
    audience_demographics: Dict[str, Any] = field(default_factory=dict)


@dataclass
class NormalizedAccountInfo:
    """Basic account info — universal shape."""
    account_id: str
    name: str = ""
    platform: str = ""
    currency: str = "USD"
    timezone: str = "UTC"
    status: str = "ACTIVE"


# =========================================================
# ABSTRACT PLATFORM ADAPTER
# Every platform (Meta, Google, TikTok...) must implement this.
# =========================================================

class AdsPlatformService(ABC):
    """
    The interface contract. Every ad platform adapter must implement
    all of these methods. Our analysis tools call these methods and
    don't care which platform is behind them.
    """

    @property
    @abstractmethod
    def platform_name(self) -> str:
        """Return the platform identifier: 'meta', 'google', 'tiktok', etc."""
        ...

    # -----------------------------------------------------------
    # ACCOUNT
    # -----------------------------------------------------------
    @abstractmethod
    async def get_account_info(
        self, account_id: str, credentials: Dict[str, Any]
    ) -> NormalizedAccountInfo:
        """Fetch basic account details (name, currency, timezone)."""
        ...

    # -----------------------------------------------------------
    # DATA FETCHING (Read)
    # -----------------------------------------------------------
    @abstractmethod
    async def fetch_campaigns(
        self, account_id: str, credentials: Dict[str, Any],
        status_filter: Optional[str] = None
    ) -> List[NormalizedCampaign]:
        """Fetch all campaigns with their hierarchy (ad groups + ads) and daily metrics."""
        ...

    @abstractmethod
    async def fetch_campaign_insights(
        self, account_id: str, campaign_id: str, credentials: Dict[str, Any],
        date_from: Optional[str] = None, date_to: Optional[str] = None
    ) -> List[NormalizedDailySummary]:
        """Fetch daily performance metrics for a specific campaign."""
        ...

    @abstractmethod
    async def fetch_creatives(
        self, account_id: str, credentials: Dict[str, Any]
    ) -> List[NormalizedAd]:
        """Fetch all ad creatives (images, videos, headlines, etc.)."""
        ...

    # -----------------------------------------------------------
    # CAMPAIGN CREATION (Write)
    # -----------------------------------------------------------
    @abstractmethod
    async def create_campaign(
        self, account_id: str, credentials: Dict[str, Any],
        campaign_params: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Create a new campaign on the platform.
        Returns platform-specific IDs of created entities.
        """
        ...

    @abstractmethod
    async def update_campaign(
        self, account_id: str, campaign_id: str, credentials: Dict[str, Any],
        updates: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Update an existing campaign's settings."""
        ...

    @abstractmethod
    async def pause_campaign(
        self, account_id: str, campaign_id: str, credentials: Dict[str, Any]
    ) -> bool:
        """Pause an active campaign."""
        ...

    # -----------------------------------------------------------
    # TRACKING / PIXEL
    # -----------------------------------------------------------
    @abstractmethod
    async def get_tracking_status(
        self, account_id: str, credentials: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Check tracking pixel/tag status.
        Meta: Facebook Pixel + Conversions API
        Google: Google Tag + Conversion Tracking
        """
        ...

    # -----------------------------------------------------------
    # DATA SYNC (to local DB)
    # -----------------------------------------------------------
    @abstractmethod
    async def sync_data(
        self, account_id: str, credentials: Dict[str, Any],
        days_back: int = 30
    ) -> Dict[str, Any]:
        """
        Pull data from the platform API and store in our local database.
        Returns a summary of what was synced.
        """
        ...
