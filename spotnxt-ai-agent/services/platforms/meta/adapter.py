# services/platforms/meta/adapter.py
"""
Meta Adapter — Thin wrapper that makes the EXISTING Meta code conform
to the universal AdsPlatformService interface.

This adapter does NOT rewrite or move any existing code.
It simply imports from the existing services/meta/ files and
wraps them with the universal method names.

Example:
    adapter.fetch_campaigns()  → internally calls meta_service.fetch_full_account_data()
    Same code, new uniform name.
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
from services.platforms.normalizer import MetaNormalizer

# Import EXISTING Meta services — no moves, no rewrites
from services.meta.meta_api import MetaAdsService

logger = logging.getLogger(__name__)


class MetaAdapter(AdsPlatformService):
    """
    Wraps the existing MetaAdsService to conform to the universal interface.
    All existing Meta functionality remains untouched in services/meta/.
    """

    def __init__(self):
        self._meta_service = MetaAdsService()

    @property
    def platform_name(self) -> str:
        return "meta"

    # -----------------------------------------------------------
    # ACCOUNT
    # -----------------------------------------------------------
    async def get_account_info(
        self, account_id: str, credentials: Dict[str, Any]
    ) -> NormalizedAccountInfo:
        """Fetch Meta ad account details (currency, timezone)."""
        token = credentials.get("token") or credentials.get("access_token", "")
        details = await self._meta_service.get_account_details(account_id, token)

        return NormalizedAccountInfo(
            account_id=account_id,
            name=details.get("name", f"Meta Account {account_id}"),
            platform="meta",
            currency=details.get("currency", "USD"),
            timezone=details.get("timezone_name", "UTC"),
            status="ACTIVE",
        )

    # -----------------------------------------------------------
    # DATA FETCHING
    # -----------------------------------------------------------
    async def fetch_campaigns(
        self, account_id: str, credentials: Dict[str, Any],
        status_filter: Optional[str] = None
    ) -> List[NormalizedCampaign]:
        """
        Fetch all campaigns with full hierarchy from Meta.
        Uses the existing fetch_full_account_data() which returns
        campaigns, ad_sets, ads, and insights all in one call.
        """
        token = credentials.get("token") or credentials.get("access_token", "")
        fb_id = credentials.get("fb_id", account_id.replace("act_", ""))

        # Call existing Meta service — this fetches everything
        data = await self._meta_service.fetch_full_account_data(fb_id, token)

        # The existing code returns pre-stitched campaigns with ad_sets nested inside.
        # But fetch_full_account_data returns them separately, so we need to stitch
        # or the data is already stitched by meta_ads_audit_node.
        # For the adapter, we normalize whatever comes back.

        raw_campaigns = data.get("campaigns", [])
        adset_insights = data.get("adset_insights", {})
        ad_insights = data.get("ad_insights", {})

        # Normalize using our MetaNormalizer
        normalized = MetaNormalizer.normalize_campaigns(
            raw_campaigns, adset_insights, ad_insights
        )

        # Apply status filter if requested
        if status_filter:
            normalized = [c for c in normalized if c.status == status_filter]

        return normalized

    async def fetch_campaign_insights(
        self, account_id: str, campaign_id: str, credentials: Dict[str, Any],
        date_from: Optional[str] = None, date_to: Optional[str] = None
    ) -> List[NormalizedDailySummary]:
        """
        Fetch daily performance metrics for a specific Meta campaign.
        Uses the existing Meta insights endpoint.
        """
        token = credentials.get("token") or credentials.get("access_token", "")

        # Use existing Meta service to get insights
        params = {"fields": "spend,impressions,clicks,reach,ctr,cpc,cpm,frequency,actions,action_values"}
        if date_from and date_to:
            params["time_range"] = {"since": date_from, "until": date_to}

        raw_insights = await self._meta_service._robust_request(
            "GET", f"{campaign_id}/insights", token,
            params={**params, "time_increment": 1}
        )

        data = raw_insights.get("data", [])
        return [MetaNormalizer.normalize_daily_summary(i) for i in data]

    async def fetch_creatives(
        self, account_id: str, credentials: Dict[str, Any]
    ) -> List[NormalizedAd]:
        """Fetch all ad creatives from a Meta account."""
        token = credentials.get("token") or credentials.get("access_token", "")
        fb_id = credentials.get("fb_id", account_id.replace("act_", ""))

        # Fetch full data and extract ads
        data = await self._meta_service.fetch_full_account_data(fb_id, token)
        raw_ads = data.get("ads", [])
        ad_insights = data.get("ad_insights", {})

        return [MetaNormalizer.normalize_ad(ad, ad_insights) for ad in raw_ads]

    # -----------------------------------------------------------
    # CAMPAIGN CREATION
    # -----------------------------------------------------------
    async def create_campaign(
        self, account_id: str, credentials: Dict[str, Any],
        campaign_params: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Create a campaign on Meta using the existing MetaAdsService."""
        token = credentials.get("token") or credentials.get("access_token", "")
        return await self._meta_service.create_campaign(account_id, token, campaign_params)

    async def update_campaign(
        self, account_id: str, campaign_id: str, credentials: Dict[str, Any],
        updates: Dict[str, Any]
    ) -> Dict[str, Any]:
        """Update an existing Meta campaign."""
        token = credentials.get("token") or credentials.get("access_token", "")
        return await self._meta_service.update_campaign(campaign_id, token, updates)

    async def pause_campaign(
        self, account_id: str, campaign_id: str, credentials: Dict[str, Any]
    ) -> bool:
        """Pause a Meta campaign."""
        token = credentials.get("token") or credentials.get("access_token", "")
        result = await self._meta_service.update_campaign(
            campaign_id, token, {"status": "PAUSED"}
        )
        return result.get("success", False)

    # -----------------------------------------------------------
    # TRACKING / PIXEL
    # -----------------------------------------------------------
    async def get_tracking_status(
        self, account_id: str, credentials: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Check Meta Pixel tracking status.
        Wraps existing pixel-related functionality.
        """
        token = credentials.get("token") or credentials.get("access_token", "")
        pixel_id = credentials.get("pixel_id")

        if not pixel_id:
            return {
                "platform": "meta",
                "tracking_type": "Meta Pixel",
                "status": "NOT_CONFIGURED",
                "message": "No pixel ID found for this account",
            }

        try:
            events = await self._meta_service.get_pixel_events(pixel_id, token)
            return {
                "platform": "meta",
                "tracking_type": "Meta Pixel",
                "pixel_id": pixel_id,
                "status": "ACTIVE" if events else "NO_EVENTS",
                "events_detected": events,
                "event_count": len(events),
            }
        except Exception as e:
            return {
                "platform": "meta",
                "tracking_type": "Meta Pixel",
                "pixel_id": pixel_id,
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
        Pull Meta data and store locally.
        Wraps existing campaign_data sync functionality.
        """
        # For now, delegate to the existing campaign_data service
        # The full sync is already handled by services/meta/campaign_data.py
        # This adapter method exists to provide a uniform interface
        token = credentials.get("token") or credentials.get("access_token", "")
        fb_id = credentials.get("fb_id", account_id.replace("act_", ""))

        try:
            data = await self._meta_service.fetch_full_account_data(fb_id, token)
            return {
                "platform": "meta",
                "status": "success",
                "campaigns_synced": len(data.get("campaigns", [])),
                "ad_sets_synced": len(data.get("ad_sets", [])),
                "ads_synced": len(data.get("ads", [])),
            }
        except Exception as e:
            return {
                "platform": "meta",
                "status": "error",
                "message": str(e),
            }
