# services/platforms/meta/adapter.py
"""
Meta Ads Adapter — Scenario C

Thin wrapper that makes the existing Meta code conform to the 
AdsPlatformService interface. It simply calls the existing functions 
— no new logic. Just uniform naming.

Key Point: This adapter does NOT rewrite anything. It wraps existing 
functions so our unified system can call them through a standard interface.

Example:
    adapter.fetch_campaigns() internally calls meta_service.get_ad_campaigns()
    — same code, new uniform name.
"""

import logging
from typing import Any, Dict, List, Optional

from services.platforms.base import (
    AdsPlatformService,
    NormalizedCampaign,
    NormalizedAdGroup,
    NormalizedAd,
    NormalizedInsight,
    NormalizedCreative,
    TrackingStatus,
)
from services.platforms.normalizer import MetaNormalizer

log = logging.getLogger("meta_adapter")


class MetaAdapter(AdsPlatformService):
    """
    Adapts existing Meta (Facebook) Ads services to the universal interface.
    
    All methods delegate to the existing MetaAdsService class 
    (services/meta/meta_api.py) and MetaCampaignData (services/meta/campaign_data.py).
    The normalizer handles converting Meta's JSON format to our universal format.
    """
    
    def __init__(self, **kwargs):
        super().__init__(platform_name="meta")
        # Lazy import to avoid circular deps
        from services.meta.meta_api import MetaAdsService
        self._api = MetaAdsService()
    
    # -------------------------------------------------------------------------
    # DATA FETCHING
    # -------------------------------------------------------------------------
    
    async def fetch_campaigns(
        self, 
        account_id: str, 
        access_token: str,
        **kwargs
    ) -> List[NormalizedCampaign]:
        """Fetch Meta campaigns and normalize."""
        clean_id = account_id.replace("act_", "")
        raw_campaigns = await self._api.get_ad_campaigns(
            ad_account_id=clean_id,
            access_token=access_token,
        )
        return MetaNormalizer.normalize_campaigns(raw_campaigns)
    
    async def fetch_ad_groups(
        self, 
        account_id: str, 
        access_token: str,
        campaign_id: Optional[str] = None,
        **kwargs
    ) -> List[NormalizedAdGroup]:
        """Fetch Meta Ad Sets and normalize to ad groups."""
        clean_id = account_id.replace("act_", "")
        
        if campaign_id:
            raw_adsets = await self._api.get_adsets_for_campaign(
                campaign_fb_id=campaign_id,
                access_token=access_token,
            )
        else:
            raw_adsets = await self._api.get_all_ad_sets_light(
                ad_account_id=clean_id,
                access_token=access_token,
            )
        
        return MetaNormalizer.normalize_ad_groups(raw_adsets)
    
    async def fetch_ads(
        self, 
        account_id: str, 
        access_token: str,
        campaign_id: Optional[str] = None,
        ad_group_id: Optional[str] = None,
        **kwargs
    ) -> List[NormalizedAd]:
        """Fetch Meta Ads and normalize."""
        clean_id = account_id.replace("act_", "")
        
        if campaign_id:
            raw_ads = await self._api.get_ads_for_campaign(
                campaign_fb_id=campaign_id,
                access_token=access_token,
            )
        else:
            raw_ads = await self._api.get_all_ads_light(
                ad_account_id=clean_id,
                access_token=access_token,
            )
        
        return MetaNormalizer.normalize_ads(raw_ads)
    
    async def fetch_insights(
        self, 
        account_id: str, 
        access_token: str,
        date_range: Optional[Dict[str, str]] = None,
        level: str = "campaign",
        **kwargs
    ) -> List[NormalizedInsight]:
        """Fetch Meta Insights and normalize."""
        clean_id = account_id.replace("act_", "")
        raw_insights = await self._api.get_campaign_insights_bulk(
            ad_account_id=clean_id,
            access_token=access_token,
        )
        return MetaNormalizer.normalize_insights(raw_insights)
    
    async def fetch_creatives(
        self, 
        account_id: str, 
        access_token: str,
        campaign_id: Optional[str] = None,
        **kwargs
    ) -> List[NormalizedCreative]:
        """Fetch Meta creatives. Delegates to ad fetching with creative expansion."""
        # Meta creatives are embedded in the ad objects
        ads = await self.fetch_ads(account_id, access_token, campaign_id=campaign_id)
        
        creatives = []
        for ad in ads:
            creative = NormalizedCreative(
                platform=self.platform_name,
                platform_id=ad.extra.get("creative_id", ""),
                ad_platform_id=ad.platform_id,
                name=ad.name,
                creative_type=ad.ad_type,
                headline=ad.headlines[0] if ad.headlines else "",
                description=ad.descriptions[0] if ad.descriptions else "",
                destination_url=ad.destination_url,
                image_url=ad.image_url,
            )
            creatives.append(creative)
        
        return creatives
    
    # -------------------------------------------------------------------------
    # TRACKING
    # -------------------------------------------------------------------------
    
    async def get_tracking_status(
        self, 
        account_id: str, 
        access_token: str,
        **kwargs
    ) -> TrackingStatus:
        """Check Meta Pixel status."""
        # This would integrate with the existing pixel_audit.py logic
        return TrackingStatus(
            platform=self.platform_name,
            is_installed=False,
            pixel_id="",
            events_tracked=[],
        )
    
    # -------------------------------------------------------------------------
    # CAMPAIGN CREATION
    # -------------------------------------------------------------------------
    
    async def create_campaign(
        self, 
        account_id: str, 
        access_token: str,
        params: Dict[str, Any],
        **kwargs
    ) -> Dict[str, Any]:
        """Create a Meta campaign using the existing API."""
        return await self._api.create_campaign(
            ad_account_id=account_id,
            access_token=access_token,
            campaign_params=params,
        )
    
    async def create_ad_group(
        self, 
        account_id: str, 
        access_token: str,
        params: Dict[str, Any],
        **kwargs
    ) -> Dict[str, Any]:
        """Create a Meta Ad Set."""
        return await self._api.create_ad_set(
            ad_account_id=account_id,
            access_token=access_token,
            adset_params=params,
        )
    
    async def create_ad(
        self, 
        account_id: str, 
        access_token: str,
        params: Dict[str, Any],
        **kwargs
    ) -> Dict[str, Any]:
        """Create a Meta Ad."""
        return await self._api.create_ad(
            ad_account_id=account_id,
            access_token=access_token,
            ad_params=params,
        )
    
    # -------------------------------------------------------------------------
    # DATA SYNC
    # -------------------------------------------------------------------------
    
    async def sync_account_data(
        self, 
        account_id: str, 
        access_token: str,
        db_session: Any,
        **kwargs
    ) -> Dict[str, int]:
        """Full Meta data sync — delegates to existing campaign_data.py."""
        from services.meta.campaign_data import run_background_sync
        
        # The existing sync uses internal DB account IDs
        internal_id = kwargs.get("internal_account_id")
        if internal_id:
            await run_background_sync(internal_id)
        
        return {"status": "sync_started"}
    
    async def fast_sync(
        self, 
        account_id: str, 
        access_token: str,
        db_session: Any,
        **kwargs
    ) -> Dict[str, int]:
        """Lightweight Meta sync — delegates to existing fast_sync."""
        from services.meta.campaign_data import run_fast_sync
        
        internal_id = kwargs.get("internal_account_id")
        if internal_id:
            await run_fast_sync(internal_id)
        
        return {"status": "fast_sync_started"}
    
    # -------------------------------------------------------------------------
    # ACCOUNT INFO
    # -------------------------------------------------------------------------
    
    async def get_account_details(
        self, 
        account_id: str, 
        access_token: str,
        **kwargs
    ) -> Dict[str, Any]:
        """Fetch Meta ad account details."""
        return await self._api.get_account_details(
            ad_account_id=account_id,
            access_token=access_token,
        )
