# services/platforms/base.py
"""
Abstract Base Interface for Ad Platform Adapters (Scenario C)

Every ad platform (Meta, Google, TikTok, LinkedIn) must implement this
interface. The rest of the system (agents, audit tools, insights generator,
rules engine) only calls methods defined here — never platform-specific code.

This is the SINGLE contract that makes the entire multi-platform system work.
"""

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional
from dataclasses import dataclass, field


# =============================================================================
# Universal Data Models (Platform-Agnostic)
# =============================================================================

@dataclass
class NormalizedCampaign:
    """Universal campaign representation — works for Meta, Google, or any platform."""
    platform: str                       # "meta" | "google" | "tiktok"
    platform_id: str                    # Platform's native ID (e.g., FB campaign ID, Google campaign ID)
    internal_id: Optional[int] = None   # Our DB primary key
    name: str = ""
    status: str = ""                    # ACTIVE / PAUSED / REMOVED / ENABLED
    objective: str = ""                 # Meta: OUTCOME_TRAFFIC / Google: SEARCH, DISPLAY, etc.
    campaign_type: str = ""             # Google: SEARCH/DISPLAY/VIDEO | Meta: derived from objective
    budget: float = 0.0                 # Daily budget (normalized to major currency units)
    budget_type: str = "DAILY"          # DAILY | LIFETIME
    bidding_strategy: str = ""          # LOWEST_COST / TARGET_CPA / MAXIMIZE_CLICKS etc.
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    extra: Dict[str, Any] = field(default_factory=dict)  # Platform-specific fields


@dataclass
class NormalizedAdGroup:
    """Universal ad group / ad set representation."""
    platform: str
    platform_id: str
    internal_id: Optional[int] = None
    campaign_platform_id: str = ""
    name: str = ""
    status: str = ""
    budget: float = 0.0                 # Meta: ad set daily budget / Google: ad group CPC bid
    optimization_goal: str = ""
    targeting: Dict[str, Any] = field(default_factory=dict)
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass
class NormalizedAd:
    """Universal ad representation."""
    platform: str
    platform_id: str
    internal_id: Optional[int] = None
    ad_group_platform_id: str = ""
    name: str = ""
    status: str = ""
    ad_type: str = ""                   # IMAGE / VIDEO / RESPONSIVE_SEARCH / DISPLAY etc.
    headlines: List[str] = field(default_factory=list)
    descriptions: List[str] = field(default_factory=list)
    destination_url: str = ""
    image_url: str = ""
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass
class NormalizedInsight:
    """Universal daily performance metric."""
    platform: str
    campaign_platform_id: str = ""
    ad_group_platform_id: str = ""
    ad_platform_id: str = ""
    date: str = ""                      # YYYY-MM-DD
    spend: float = 0.0
    impressions: int = 0
    clicks: int = 0
    reach: int = 0
    conversions: float = 0.0
    revenue: float = 0.0
    ctr: float = 0.0
    cpc: float = 0.0
    cpm: float = 0.0
    cpa: float = 0.0
    roas: float = 0.0
    frequency: float = 0.0
    # Google-specific (nullable for Meta)
    quality_score: Optional[float] = None
    impression_share: Optional[float] = None
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass
class NormalizedCreative:
    """Universal creative asset representation."""
    platform: str
    platform_id: str = ""
    ad_platform_id: str = ""
    name: str = ""
    creative_type: str = ""             # IMAGE / VIDEO / CAROUSEL / RESPONSIVE_SEARCH
    primary_text: str = ""
    headline: str = ""
    description: str = ""
    destination_url: str = ""
    image_url: str = ""
    video_url: str = ""
    call_to_action: str = ""
    # Google RSA: multiple headlines/descriptions
    headlines: List[str] = field(default_factory=list)
    descriptions: List[str] = field(default_factory=list)
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass
class TrackingStatus:
    """Universal tracking/pixel status."""
    platform: str
    is_installed: bool = False
    pixel_id: str = ""
    tag_id: str = ""                    # Google Tag ID
    events_tracked: List[str] = field(default_factory=list)
    last_fired: Optional[str] = None
    extra: Dict[str, Any] = field(default_factory=dict)


# =============================================================================
# Abstract Base Class — The Contract
# =============================================================================

class AdsPlatformService(ABC):
    """
    The universal interface that every ad platform adapter MUST implement.
    
    Any analysis tool, audit agent, or rules engine should ONLY call methods
    defined in this class. This ensures platform independence.
    
    Args:
        platform_name: "meta" | "google" | "tiktok" etc.
    """
    
    def __init__(self, platform_name: str):
        self.platform_name = platform_name
    
    # -------------------------------------------------------------------------
    # DATA FETCHING — Read Operations
    # -------------------------------------------------------------------------
    
    @abstractmethod
    async def fetch_campaigns(
        self, 
        account_id: str, 
        access_token: str,
        **kwargs
    ) -> List[NormalizedCampaign]:
        """
        Fetch all campaigns for an ad account.
        Returns a list of NormalizedCampaign objects.
        """
        ...
    
    @abstractmethod
    async def fetch_ad_groups(
        self, 
        account_id: str, 
        access_token: str,
        campaign_id: Optional[str] = None,
        **kwargs
    ) -> List[NormalizedAdGroup]:
        """
        Fetch ad groups (Meta: Ad Sets / Google: Ad Groups).
        Optionally filter by campaign_id.
        """
        ...
    
    @abstractmethod
    async def fetch_ads(
        self, 
        account_id: str, 
        access_token: str,
        campaign_id: Optional[str] = None,
        ad_group_id: Optional[str] = None,
        **kwargs
    ) -> List[NormalizedAd]:
        """
        Fetch individual ads.
        Optionally filter by campaign or ad group.
        """
        ...
    
    @abstractmethod
    async def fetch_insights(
        self, 
        account_id: str, 
        access_token: str,
        date_range: Optional[Dict[str, str]] = None,
        level: str = "campaign",
        **kwargs
    ) -> List[NormalizedInsight]:
        """
        Fetch performance metrics/insights.
        
        Args:
            date_range: {"since": "YYYY-MM-DD", "until": "YYYY-MM-DD"}
            level: "campaign" | "ad_group" | "ad"
        """
        ...
    
    @abstractmethod
    async def fetch_creatives(
        self, 
        account_id: str, 
        access_token: str,
        campaign_id: Optional[str] = None,
        **kwargs
    ) -> List[NormalizedCreative]:
        """
        Fetch creative assets (ad copy, images, videos).
        """
        ...
    
    # -------------------------------------------------------------------------
    # TRACKING / PIXEL STATUS
    # -------------------------------------------------------------------------
    
    @abstractmethod
    async def get_tracking_status(
        self, 
        account_id: str, 
        access_token: str,
        **kwargs
    ) -> TrackingStatus:
        """
        Check tracking pixel/tag installation status.
        Meta: Pixel + Conversions API status
        Google: Google Tag + Conversion Tracking status
        """
        ...
    
    # -------------------------------------------------------------------------
    # CAMPAIGN CREATION — Write Operations
    # -------------------------------------------------------------------------
    
    @abstractmethod
    async def create_campaign(
        self, 
        account_id: str, 
        access_token: str,
        params: Dict[str, Any],
        **kwargs
    ) -> Dict[str, Any]:
        """
        Create a new campaign on the platform.
        Returns the platform's response with the new campaign ID.
        """
        ...
    
    @abstractmethod
    async def create_ad_group(
        self, 
        account_id: str, 
        access_token: str,
        params: Dict[str, Any],
        **kwargs
    ) -> Dict[str, Any]:
        """
        Create an ad group / ad set.
        """
        ...
    
    @abstractmethod
    async def create_ad(
        self, 
        account_id: str, 
        access_token: str,
        params: Dict[str, Any],
        **kwargs
    ) -> Dict[str, Any]:
        """
        Create an individual ad.
        """
        ...
    
    # -------------------------------------------------------------------------
    # DATA SYNC — Persist to Database
    # -------------------------------------------------------------------------
    
    @abstractmethod
    async def sync_account_data(
        self, 
        account_id: str, 
        access_token: str,
        db_session: Any,
        **kwargs
    ) -> Dict[str, int]:
        """
        Full sync: Fetch all data from the platform and persist to database.
        
        Returns a summary dict like:
            {"campaigns": 15, "ad_groups": 42, "ads": 120, "insights": 450}
        """
        ...

    @abstractmethod
    async def fast_sync(
        self, 
        account_id: str, 
        access_token: str,
        db_session: Any,
        **kwargs
    ) -> Dict[str, int]:
        """
        Lightweight sync: Only fetch campaign names/status (1 API call).
        Used for immediate page-load response.
        """
        ...
    
    # -------------------------------------------------------------------------
    # ACCOUNT INFO
    # -------------------------------------------------------------------------
    
    @abstractmethod
    async def get_account_details(
        self, 
        account_id: str, 
        access_token: str,
        **kwargs
    ) -> Dict[str, Any]:
        """
        Fetch account-level details (currency, timezone, name).
        """
        ...
