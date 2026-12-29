# services/platforms/google/adapter.py
"""
Google Ads Adapter — Scenario C

Implements the AdsPlatformService interface for Google Ads.
Maps universal method names (like fetch_campaigns) to Google-specific API calls.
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
from services.platforms.normalizer import GoogleNormalizer

log = logging.getLogger("google_adapter")


class GoogleAdapter(AdsPlatformService):
    """
    Adapts Google Ads API to the universal AdsPlatformService interface.
    
    Uses GoogleAdsApiClient for raw API calls and GoogleNormalizer
    for converting Google's data format to our universal format.
    """
    
    def __init__(self, **kwargs):
        super().__init__(platform_name="google")
        from services.platforms.google.api import GoogleAdsApiClient
        self._api = GoogleAdsApiClient()
    
    # -------------------------------------------------------------------------
    # DATA FETCHING
    # -------------------------------------------------------------------------
    
    async def fetch_campaigns(
        self, 
        account_id: str, 
        access_token: str,
        **kwargs
    ) -> List[NormalizedCampaign]:
        """Fetch Google campaigns and normalize."""
        raw_campaigns = self._api.fetch_campaigns(
            customer_id=account_id,
            access_token=access_token,
        )
        return GoogleNormalizer.normalize_campaigns(raw_campaigns)
    
    async def fetch_ad_groups(
        self, 
        account_id: str, 
        access_token: str,
        campaign_id: Optional[str] = None,
        **kwargs
    ) -> List[NormalizedAdGroup]:
        """Fetch Google Ad Groups and normalize."""
        raw_ad_groups = self._api.fetch_ad_groups(
            customer_id=account_id,
            access_token=access_token,
            campaign_id=campaign_id,
        )
        return GoogleNormalizer.normalize_ad_groups(raw_ad_groups)
    
    async def fetch_ads(
        self, 
        account_id: str, 
        access_token: str,
        campaign_id: Optional[str] = None,
        ad_group_id: Optional[str] = None,
        **kwargs
    ) -> List[NormalizedAd]:
        """Fetch Google Ads and normalize."""
        raw_ads = self._api.fetch_ads(
            customer_id=account_id,
            access_token=access_token,
            campaign_id=campaign_id,
            ad_group_id=ad_group_id,
        )
        return GoogleNormalizer.normalize_ads(raw_ads)
    
    async def fetch_insights(
        self, 
        account_id: str, 
        access_token: str,
        date_range: Optional[Dict[str, str]] = None,
        level: str = "campaign",
        **kwargs
    ) -> List[NormalizedInsight]:
        """Fetch Google campaign metrics and normalize."""
        raw_metrics = self._api.fetch_campaign_metrics(
            customer_id=account_id,
            access_token=access_token,
            date_range=date_range,
        )
        return GoogleNormalizer.normalize_insights(raw_metrics)
    
    async def fetch_creatives(
        self, 
        account_id: str, 
        access_token: str,
        campaign_id: Optional[str] = None,
        **kwargs
    ) -> List[NormalizedCreative]:
        """Fetch Google ad creatives (RSA headlines/descriptions)."""
        ads = await self.fetch_ads(account_id, access_token, campaign_id=campaign_id)
        
        creatives = []
        for ad in ads:
            creative = NormalizedCreative(
                platform=self.platform_name,
                ad_platform_id=ad.platform_id,
                name=ad.name,
                creative_type=ad.ad_type,
                headlines=ad.headlines,
                descriptions=ad.descriptions,
                destination_url=ad.destination_url,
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
        """Check Google Tag / Conversion Tracking status."""
        # Google Tag checking would require Google Tag Manager API
        return TrackingStatus(
            platform=self.platform_name,
            is_installed=False,
            tag_id="",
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
        """Create a Google Ads campaign using Mutate API."""
        customer_id = self._api._clean_customer_id(account_id)
        
        # We need a budget first for Google Ads campaigns, but for simplicity
        # we assume params contains the proper structure or we create a placeholder.
        operation = {
            "create": {
                "name": params.get("name", "New Google Campaign"),
                "status": params.get("status", "PAUSED"),
                "advertisingChannelType": params.get("objective", "SEARCH"),
                # Budget and bidding strategy need to be linked here
            }
        }
        
        # Add budget resource name if provided
        if "campaign_budget" in params:
            operation["create"]["campaignBudget"] = params["campaign_budget"]
            
        try:
            result = self._api.mutate(
                customer_id=customer_id,
                access_token=access_token,
                service_name="campaigns",
                operations=[operation]
            )
            return {"status": "success", "result": result}
        except Exception as e:
            return {"status": "error", "message": str(e)}
    
    async def create_ad_group(
        self, 
        account_id: str, 
        access_token: str,
        params: Dict[str, Any],
        **kwargs
    ) -> Dict[str, Any]:
        """Create a Google Ad Group."""
        customer_id = self._api._clean_customer_id(account_id)
        
        operation = {
            "create": {
                "campaign": params.get("campaign_resource_name", ""),
                "name": params.get("name", "New Ad Group"),
                "status": params.get("status", "PAUSED"),
                "type": params.get("type", "SEARCH_STANDARD")
            }
        }
        
        try:
            result = self._api.mutate(
                customer_id=customer_id,
                access_token=access_token,
                service_name="adGroups",
                operations=[operation]
            )
            return {"status": "success", "result": result}
        except Exception as e:
            return {"status": "error", "message": str(e)}
    
    async def create_ad(
        self, 
        account_id: str, 
        access_token: str,
        params: Dict[str, Any],
        **kwargs
    ) -> Dict[str, Any]:
        """Create a Google Ad."""
        customer_id = self._api._clean_customer_id(account_id)
        
        operation = {
            "create": {
                "adGroup": params.get("ad_group_resource_name", ""),
                "status": params.get("status", "PAUSED"),
                "ad": {
                    "finalUrls": [params.get("link_url", "https://example.com")],
                    # Depending on the ad type, textAd, responsiveSearchAd, etc
                    # For simplicity, assuming a generic text ad structure passed in params
                }
            }
        }
        
        # Add ad content based on type (simplified)
        if "headline" in params:
            operation["create"]["ad"]["textAd"] = {
                "headline": params.get("headline", ""),
                "description1": params.get("description", "")
            }
            
        try:
            result = self._api.mutate(
                customer_id=customer_id,
                access_token=access_token,
                service_name="adGroupAds",
                operations=[operation]
            )
            return {"status": "success", "result": result}
        except Exception as e:
            return {"status": "error", "message": str(e)}
    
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
        """Full Google data sync."""
        from services.platforms.google.data_sync import google_full_sync
        
        internal_id = kwargs.get("internal_account_id")
        if internal_id:
            return await google_full_sync(db_session, internal_id)
        
        return {"status": "missing_internal_id"}
    
    async def fast_sync(
        self, 
        account_id: str, 
        access_token: str,
        db_session: Any,
        **kwargs
    ) -> Dict[str, int]:
        """Lightweight Google sync."""
        from services.platforms.google.data_sync import google_fast_sync
        
        internal_id = kwargs.get("internal_account_id")
        if internal_id:
            return await google_fast_sync(db_session, internal_id)
        
        return {"status": "missing_internal_id"}
    
    # -------------------------------------------------------------------------
    # ACCOUNT INFO
    # -------------------------------------------------------------------------
    
    async def get_account_details(
        self, 
        account_id: str, 
        access_token: str,
        **kwargs
    ) -> Dict[str, Any]:
        """Fetch Google Ads account details."""
        # Would use CustomerService to get account info
        return {
            "customer_id": account_id,
            "platform": "google",
        }
