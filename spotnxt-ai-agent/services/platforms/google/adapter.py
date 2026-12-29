# services/platforms/google/adapter.py
"""
Google Adapter — Implements the AdsPlatformService interface for Google Ads.

Maps our universal method names (like fetch_campaigns) to Google-specific
API calls via the GoogleAdsApiService, GoogleDataSyncService, and
GoogleCampaignPublisher.

This is the single entry point that the rest of the system uses to
interact with Google Ads. The factory returns this when you call
get_platform_adapter("google").
"""

import logging
from typing import Any, Dict, List, Optional

from services.platforms.base import (
    AdsPlatformService,
    NormalizedCampaign,
    NormalizedAdGroup,
    NormalizedAd,
    NormalizedDailySummary,
    NormalizedAccountInfo,
)
from services.platforms.normalizer import GoogleNormalizer
from services.platforms.google.auth import build_google_ads_client
from services.platforms.google.api import GoogleAdsApiService
from services.platforms.google.publisher import GoogleCampaignPublisher

logger = logging.getLogger(__name__)


class GoogleAdapter(AdsPlatformService):
    """
    Implements the universal AdsPlatformService interface for Google Ads.
    Delegates to GoogleAdsApiService for data fetching and
    GoogleCampaignPublisher for campaign creation.
    """

    def __init__(self):
        self._api = GoogleAdsApiService()
        self._publisher = GoogleCampaignPublisher()

    @property
    def platform_name(self) -> str:
        return "google"

    def _build_client(self, credentials: Dict[str, Any]):
        """Build a GoogleAdsClient from credentials dict."""
        return build_google_ads_client(
            refresh_token=credentials.get("refresh_token", ""),
            customer_id=credentials.get("customer_id"),
            login_customer_id=credentials.get("login_customer_id"),
        )

    # -----------------------------------------------------------
    # ACCOUNT
    # -----------------------------------------------------------
    async def get_account_info(
        self, account_id: str, credentials: Dict[str, Any]
    ) -> NormalizedAccountInfo:
        """Fetch Google Ads account details."""
        client = self._build_client(credentials)
        customer_id = account_id.replace("-", "")
        
        info = self._api.get_account_info(client, customer_id)
        
        return NormalizedAccountInfo(
            account_id=customer_id,
            name=info.get("name", f"Google Ads Account {customer_id}"),
            platform="google",
            currency=info.get("currency", "USD"),
            timezone=info.get("timezone", "UTC"),
            status=info.get("status", "ACTIVE"),
        )

    # -----------------------------------------------------------
    # DATA FETCHING
    # -----------------------------------------------------------
    async def fetch_campaigns(
        self, account_id: str, credentials: Dict[str, Any],
        status_filter: Optional[str] = None
    ) -> List[NormalizedCampaign]:
        """
        Fetch all campaigns with full hierarchy from Google Ads.
        Includes ad groups, ads, and daily performance metrics.
        """
        client = self._build_client(credentials)
        customer_id = account_id.replace("-", "")
        
        # Fetch all data
        data = self._api.fetch_full_account_data(client, customer_id)
        
        raw_campaigns = data.get("campaigns", [])
        raw_ad_groups = data.get("ad_groups", [])
        raw_ads = data.get("ads", [])
        ad_metrics = data.get("ad_metrics", {})
        
        # Group ad groups by campaign
        ad_groups_by_campaign = {}
        for ag in raw_ad_groups:
            c_id = ag.get("campaign_id", "")
            if c_id not in ad_groups_by_campaign:
                ad_groups_by_campaign[c_id] = []
            ad_groups_by_campaign[c_id].append(ag)
        
        # Group ads by ad group
        ads_by_ad_group = {}
        for ad in raw_ads:
            ag_id = ad.get("ad_group_id", "")
            if ag_id not in ads_by_ad_group:
                ads_by_ad_group[ag_id] = []
            ads_by_ad_group[ag_id].append(ad)
        
        # Normalize using GoogleNormalizer
        normalized = GoogleNormalizer.normalize_campaigns(
            raw_campaigns, ad_groups_by_campaign, ads_by_ad_group, ad_metrics
        )
        
        # Apply status filter
        if status_filter:
            # Map common filter names
            filter_map = {"ACTIVE": "ENABLED", "ENABLED": "ENABLED", "PAUSED": "PAUSED"}
            google_status = filter_map.get(status_filter.upper(), status_filter.upper())
            normalized = [c for c in normalized if c.status == google_status]
        
        return normalized

    async def fetch_campaign_insights(
        self, account_id: str, campaign_id: str, credentials: Dict[str, Any],
        date_from: Optional[str] = None, date_to: Optional[str] = None
    ) -> List[NormalizedDailySummary]:
        """Fetch daily performance metrics for a specific Google campaign."""
        client = self._build_client(credentials)
        customer_id = account_id.replace("-", "")
        
        # Calculate days_back from date_from
        days_back = 30
        if date_from:
            from datetime import datetime
            try:
                from_date = datetime.strptime(date_from, "%Y-%m-%d")
                days_back = (datetime.now() - from_date).days
            except ValueError:
                pass
        
        metrics = self._api.get_campaign_performance(
            client, customer_id, campaign_id=campaign_id, days_back=days_back
        )
        
        daily_rows = metrics.get(campaign_id, [])
        return [GoogleNormalizer.normalize_daily_summary(row) for row in daily_rows]

    async def fetch_creatives(
        self, account_id: str, credentials: Dict[str, Any]
    ) -> List[NormalizedAd]:
        """Fetch all ads/creatives from a Google Ads account."""
        client = self._build_client(credentials)
        customer_id = account_id.replace("-", "")
        
        raw_ads = self._api.get_ads(client, customer_id)
        ad_metrics = self._api.get_ad_performance(client, customer_id)
        
        return [
            GoogleNormalizer.normalize_ad(ad, ad_metrics.get(str(ad.get("ad_id", "")), []))
            for ad in raw_ads
        ]

    # -----------------------------------------------------------
    # CAMPAIGN CREATION
    # -----------------------------------------------------------
    async def create_campaign(
        self, account_id: str, credentials: Dict[str, Any],
        campaign_params: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Create a full campaign on Google Ads (Budget + Campaign + Ad Group + Ad)."""
        customer_id = account_id.replace("-", "")
        return self._publisher.publish_campaign(credentials, customer_id, campaign_params)

    async def update_campaign(
        self, account_id: str, campaign_id: str, credentials: Dict[str, Any],
        updates: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Update an existing Google campaign."""
        client = self._build_client(credentials)
        customer_id = account_id.replace("-", "")
        
        # For now, support status updates
        if "status" in updates:
            success = self._publisher.update_campaign_status(
                client, customer_id, campaign_id, updates["status"]
            )
            return {"success": success, "updated_fields": list(updates.keys())}
        
        return {"success": False, "message": "Only status updates are currently supported"}

    async def pause_campaign(
        self, account_id: str, campaign_id: str, credentials: Dict[str, Any]
    ) -> bool:
        """Pause a Google Ads campaign."""
        client = self._build_client(credentials)
        customer_id = account_id.replace("-", "")
        return self._publisher.update_campaign_status(client, customer_id, campaign_id, "PAUSED")

    # -----------------------------------------------------------
    # TRACKING
    # -----------------------------------------------------------
    async def get_tracking_status(
        self, account_id: str, credentials: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Check Google conversion tracking status.
        Google uses Google Tag (gtag.js) + Conversion Actions instead of pixels.
        """
        client = self._build_client(credentials)
        customer_id = account_id.replace("-", "")
        
        try:
            # Query conversion actions to check tracking setup
            query = """
                SELECT
                    conversion_action.id,
                    conversion_action.name,
                    conversion_action.status,
                    conversion_action.type,
                    conversion_action.category
                FROM conversion_action
                WHERE conversion_action.status = 'ENABLED'
            """
            rows = self._api._execute_query(client, customer_id, query)
            
            actions = []
            for row in rows:
                actions.append({
                    "id": str(row.conversion_action.id),
                    "name": row.conversion_action.name,
                    "type": row.conversion_action.type_.name,
                    "category": row.conversion_action.category.name,
                })
            
            return {
                "platform": "google",
                "tracking_type": "Google Tag + Conversion Actions",
                "status": "ACTIVE" if actions else "NO_CONVERSIONS",
                "conversion_actions": actions,
                "action_count": len(actions),
            }
        except Exception as e:
            return {
                "platform": "google",
                "tracking_type": "Google Tag",
                "status": "ERROR",
                "message": str(e),
            }

    # -----------------------------------------------------------
    # DATA SYNC
    # -----------------------------------------------------------
    async def sync_data(
        self, account_id: str, credentials: Dict[str, Any],
        days_back: int = 30
    ) -> Dict[str, Any]:
        """
        Pull Google Ads data and store in local database.
        For a full DB sync, use GoogleDataSyncService.sync_account() directly
        with a DB session. This method provides a lightweight API-only sync summary.
        """
        client = self._build_client(credentials)
        customer_id = account_id.replace("-", "")
        
        try:
            data = self._api.fetch_full_account_data(client, customer_id, days_back)
            return {
                "platform": "google",
                "status": "success",
                "campaigns_fetched": len(data.get("campaigns", [])),
                "ad_groups_fetched": len(data.get("ad_groups", [])),
                "ads_fetched": len(data.get("ads", [])),
            }
        except Exception as e:
            return {
                "platform": "google",
                "status": "error",
                "message": str(e),
            }

    # -----------------------------------------------------------
    # GOOGLE-SPECIFIC METHODS (not in the base interface)
    # -----------------------------------------------------------

    async def get_quality_scores(
        self, account_id: str, credentials: Dict[str, Any]
    ) -> List[Dict[str, Any]]:
        """Fetch Quality Score breakdown for all keywords (Google-only)."""
        client = self._build_client(credentials)
        customer_id = account_id.replace("-", "")
        return self._api.get_keyword_quality_scores(client, customer_id)

    async def get_search_terms(
        self, account_id: str, credentials: Dict[str, Any],
        days_back: int = 30,
    ) -> List[Dict[str, Any]]:
        """Fetch Search Terms report (Google-only)."""
        client = self._build_client(credentials)
        customer_id = account_id.replace("-", "")
        return self._api.get_search_terms(client, customer_id, days_back)
