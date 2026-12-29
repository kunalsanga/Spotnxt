# services/platforms/google/publisher.py
"""
Google Ads Campaign Publisher.

Creates new campaigns, ad groups, and ads on Google Ads.

The creation flow is different from Meta:
    Meta:   Upload Image → Campaign → Ad Set → Creative → Ad
    Google: Campaign + Budget → Ad Group → Responsive Search Ad (multiple headlines + descriptions)

Google Ads uses "mutate" operations through the SDK — not REST POST calls like Meta.
Budget is set at the Campaign level (not ad group/ad set level).
"""

import logging
from typing import Any, Dict, List, Optional
from datetime import datetime

from google.ads.googleads.client import GoogleAdsClient
from google.ads.googleads.errors import GoogleAdsException

from services.platforms.google.auth import build_google_ads_client

logger = logging.getLogger(__name__)


class GoogleCampaignPublisher:
    """Creates campaigns, ad groups, and ads on Google Ads."""

    def _get_client(self, credentials: Dict[str, Any]) -> GoogleAdsClient:
        """Build an authenticated GoogleAdsClient."""
        return build_google_ads_client(
            refresh_token=credentials.get("refresh_token", ""),
            customer_id=credentials.get("customer_id"),
            login_customer_id=credentials.get("login_customer_id"),
        )

    def _get_customer_id(self, account_id: str) -> str:
        """Ensure customer ID has no dashes."""
        return account_id.replace("-", "")

    # -----------------------------------------------------------
    # STEP 1: CREATE CAMPAIGN BUDGET
    # -----------------------------------------------------------

    def create_campaign_budget(
        self,
        client: GoogleAdsClient,
        customer_id: str,
        budget_name: str,
        daily_budget_dollars: float,
    ) -> str:
        """
        Create a campaign budget resource.
        Google requires a separate Budget object that campaigns reference.
        
        Args:
            daily_budget_dollars: Budget in standard currency (e.g. 50.00 = $50/day)
            
        Returns:
            The resource name of the created budget (e.g., "customers/123/campaignBudgets/456")
        """
        customer_id = self._get_customer_id(customer_id)
        campaign_budget_service = client.get_service("CampaignBudgetService")
        
        # Build the budget operation
        operation = client.get_type("CampaignBudgetOperation")
        budget = operation.create
        budget.name = budget_name
        budget.amount_micros = int(daily_budget_dollars * 1_000_000)
        budget.delivery_method = client.enums.BudgetDeliveryMethodEnum.STANDARD
        
        # Execute
        response = campaign_budget_service.mutate_campaign_budgets(
            customer_id=customer_id,
            operations=[operation],
        )
        
        budget_resource = response.results[0].resource_name
        logger.info(f"✅ Created campaign budget: {budget_resource} (${daily_budget_dollars}/day)")
        return budget_resource

    # -----------------------------------------------------------
    # STEP 2: CREATE CAMPAIGN
    # -----------------------------------------------------------

    def create_campaign(
        self,
        client: GoogleAdsClient,
        customer_id: str,
        campaign_name: str,
        budget_resource_name: str,
        campaign_type: str = "SEARCH",
        bidding_strategy: str = "MAXIMIZE_CLICKS",
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> str:
        """
        Create a Google Ads campaign.
        Campaigns are created as PAUSED by default for safe review.
        
        Args:
            campaign_type: SEARCH, DISPLAY, VIDEO, SHOPPING, PERFORMANCE_MAX
            bidding_strategy: MAXIMIZE_CLICKS, MAXIMIZE_CONVERSIONS, TARGET_CPA, TARGET_ROAS
            
        Returns:
            The resource name of the created campaign
        """
        customer_id = self._get_customer_id(customer_id)
        campaign_service = client.get_service("CampaignService")
        
        operation = client.get_type("CampaignOperation")
        campaign = operation.create
        campaign.name = campaign_name
        campaign.status = client.enums.CampaignStatusEnum.PAUSED  # Safe default
        campaign.campaign_budget = budget_resource_name
        
        # Set campaign type
        channel_type_enum = client.enums.AdvertisingChannelTypeEnum
        type_map = {
            "SEARCH": channel_type_enum.SEARCH,
            "DISPLAY": channel_type_enum.DISPLAY,
            "VIDEO": channel_type_enum.VIDEO,
            "SHOPPING": channel_type_enum.SHOPPING,
            "PERFORMANCE_MAX": channel_type_enum.PERFORMANCE_MAX,
        }
        campaign.advertising_channel_type = type_map.get(
            campaign_type.upper(), channel_type_enum.SEARCH
        )
        
        # Set bidding strategy
        strategy_upper = bidding_strategy.upper()
        if strategy_upper == "MAXIMIZE_CLICKS":
            campaign.maximize_clicks.cpc_bid_ceiling_micros = 0  # No ceiling
        elif strategy_upper == "MAXIMIZE_CONVERSIONS":
            campaign.maximize_conversions.target_cpa_micros = 0
        elif strategy_upper == "TARGET_CPA":
            campaign.target_cpa.target_cpa_micros = 0  # Will be set based on params
        elif strategy_upper == "TARGET_ROAS":
            campaign.target_roas.target_roas = 0  # Will be set based on params
        else:
            campaign.maximize_clicks.cpc_bid_ceiling_micros = 0
        
        # Set dates
        if start_date:
            campaign.start_date = start_date
        if end_date:
            campaign.end_date = end_date
        
        # Set network settings for Search campaigns
        if campaign_type.upper() == "SEARCH":
            campaign.network_settings.target_google_search = True
            campaign.network_settings.target_search_network = True
            campaign.network_settings.target_content_network = False
        
        # Execute
        response = campaign_service.mutate_campaigns(
            customer_id=customer_id,
            operations=[operation],
        )
        
        campaign_resource = response.results[0].resource_name
        logger.info(f"✅ Created campaign: {campaign_resource} ({campaign_name}, type={campaign_type})")
        return campaign_resource

    # -----------------------------------------------------------
    # STEP 3: CREATE AD GROUP
    # -----------------------------------------------------------

    def create_ad_group(
        self,
        client: GoogleAdsClient,
        customer_id: str,
        campaign_resource_name: str,
        ad_group_name: str,
        cpc_bid_dollars: float = 1.0,
        ad_group_type: str = "SEARCH_STANDARD",
    ) -> str:
        """
        Create an ad group within a campaign.
        
        Args:
            cpc_bid_dollars: Default CPC bid in standard currency (e.g., 1.00 = $1.00)
            ad_group_type: SEARCH_STANDARD, DISPLAY_STANDARD, VIDEO_RESPONSIVE, etc.
            
        Returns:
            The resource name of the created ad group
        """
        customer_id = self._get_customer_id(customer_id)
        ad_group_service = client.get_service("AdGroupService")
        
        operation = client.get_type("AdGroupOperation")
        ad_group = operation.create
        ad_group.name = ad_group_name
        ad_group.campaign = campaign_resource_name
        ad_group.status = client.enums.AdGroupStatusEnum.ENABLED
        ad_group.cpc_bid_micros = int(cpc_bid_dollars * 1_000_000)
        
        # Set ad group type
        type_enum = client.enums.AdGroupTypeEnum
        type_map = {
            "SEARCH_STANDARD": type_enum.SEARCH_STANDARD,
            "DISPLAY_STANDARD": type_enum.DISPLAY_STANDARD,
            "VIDEO_RESPONSIVE": type_enum.VIDEO_RESPONSIVE,
        }
        ad_group.type_ = type_map.get(ad_group_type.upper(), type_enum.SEARCH_STANDARD)
        
        # Execute
        response = ad_group_service.mutate_ad_groups(
            customer_id=customer_id,
            operations=[operation],
        )
        
        ag_resource = response.results[0].resource_name
        logger.info(f"✅ Created ad group: {ag_resource} ({ad_group_name})")
        return ag_resource

    # -----------------------------------------------------------
    # STEP 4: ADD KEYWORDS TO AD GROUP
    # -----------------------------------------------------------

    def add_keywords(
        self,
        client: GoogleAdsClient,
        customer_id: str,
        ad_group_resource_name: str,
        keywords: List[Dict[str, str]],
    ) -> List[str]:
        """
        Add keywords to an ad group.
        
        Args:
            keywords: List of {"text": "keyword phrase", "match_type": "BROAD|PHRASE|EXACT"}
            
        Returns:
            List of resource names of created keyword criteria
        """
        customer_id = self._get_customer_id(customer_id)
        ad_group_criterion_service = client.get_service("AdGroupCriterionService")
        
        operations = []
        for kw in keywords:
            operation = client.get_type("AdGroupCriterionOperation")
            criterion = operation.create
            criterion.ad_group = ad_group_resource_name
            criterion.status = client.enums.AdGroupCriterionStatusEnum.ENABLED
            
            criterion.keyword.text = kw.get("text", "")
            
            match_type_enum = client.enums.KeywordMatchTypeEnum
            match_map = {
                "BROAD": match_type_enum.BROAD,
                "PHRASE": match_type_enum.PHRASE,
                "EXACT": match_type_enum.EXACT,
            }
            criterion.keyword.match_type = match_map.get(
                kw.get("match_type", "BROAD").upper(), match_type_enum.BROAD
            )
            
            operations.append(operation)
        
        if not operations:
            return []
        
        response = ad_group_criterion_service.mutate_ad_group_criteria(
            customer_id=customer_id,
            operations=operations,
        )
        
        resources = [r.resource_name for r in response.results]
        logger.info(f"✅ Added {len(resources)} keywords to ad group")
        return resources

    # -----------------------------------------------------------
    # STEP 5: CREATE RESPONSIVE SEARCH AD
    # -----------------------------------------------------------

    def create_responsive_search_ad(
        self,
        client: GoogleAdsClient,
        customer_id: str,
        ad_group_resource_name: str,
        headlines: List[str],
        descriptions: List[str],
        final_url: str,
        path1: str = "",
        path2: str = "",
    ) -> str:
        """
        Create a Responsive Search Ad (Google's main ad format).
        
        Google auto-mixes up to 15 headlines and 4 descriptions to find
        the best-performing combination.
        
        Args:
            headlines: List of headline strings (min 3, max 15)
            descriptions: List of description strings (min 2, max 4)
            final_url: The landing page URL
            path1/path2: Display URL path components (e.g., "shoes" "sale" → example.com/shoes/sale)
            
        Returns:
            Resource name of the created ad
        """
        customer_id = self._get_customer_id(customer_id)
        ad_group_ad_service = client.get_service("AdGroupAdService")
        
        operation = client.get_type("AdGroupAdOperation")
        ad_group_ad = operation.create
        ad_group_ad.ad_group = ad_group_resource_name
        ad_group_ad.status = client.enums.AdGroupAdStatusEnum.ENABLED
        
        ad = ad_group_ad.ad
        ad.final_urls.append(final_url)
        
        # Set display URL paths
        if path1:
            ad.responsive_search_ad.path1 = path1
        if path2:
            ad.responsive_search_ad.path2 = path2
        
        # Add headlines (min 3, max 15)
        for i, headline_text in enumerate(headlines[:15]):
            headline = client.get_type("AdTextAsset")
            headline.text = headline_text[:30]  # Google headline limit: 30 chars
            ad.responsive_search_ad.headlines.append(headline)
        
        # Add descriptions (min 2, max 4)
        for i, desc_text in enumerate(descriptions[:4]):
            description = client.get_type("AdTextAsset")
            description.text = desc_text[:90]  # Google description limit: 90 chars
            ad.responsive_search_ad.descriptions.append(description)
        
        # Execute
        response = ad_group_ad_service.mutate_ad_group_ads(
            customer_id=customer_id,
            operations=[operation],
        )
        
        ad_resource = response.results[0].resource_name
        logger.info(f"✅ Created Responsive Search Ad: {ad_resource}")
        return ad_resource

    # -----------------------------------------------------------
    # FULL PUBLISH FLOW (Orchestrates all steps)
    # -----------------------------------------------------------

    def publish_campaign(
        self,
        credentials: Dict[str, Any],
        customer_id: str,
        params: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Complete campaign creation flow:
        1. Create Budget
        2. Create Campaign (PAUSED)
        3. Create Ad Group
        4. Add Keywords
        5. Create Responsive Search Ad
        
        Args:
            credentials: {"refresh_token": "...", "login_customer_id": "..."}
            customer_id: Target Google Ads customer ID
            params: Campaign parameters from the AI agent
            
        Returns:
            Dict with all created resource names and IDs
        """
        client = self._get_client(credentials)
        customer_id = self._get_customer_id(customer_id)
        
        campaign_name = params.get("campaign_name", "AI Generated Campaign")
        
        try:
            # Step 1: Budget
            budget_resource = self.create_campaign_budget(
                client, customer_id,
                budget_name=f"{campaign_name} - Budget",
                daily_budget_dollars=float(params.get("daily_budget", 50.0)),
            )
            
            # Step 2: Campaign
            campaign_resource = self.create_campaign(
                client, customer_id,
                campaign_name=campaign_name,
                budget_resource_name=budget_resource,
                campaign_type=params.get("campaign_type", "SEARCH"),
                bidding_strategy=params.get("bidding_strategy", "MAXIMIZE_CLICKS"),
                start_date=params.get("start_date"),
                end_date=params.get("end_date"),
            )
            
            # Step 3: Ad Group
            ad_group_resource = self.create_ad_group(
                client, customer_id,
                campaign_resource_name=campaign_resource,
                ad_group_name=params.get("ad_group_name", f"{campaign_name} - Ad Group"),
                cpc_bid_dollars=float(params.get("cpc_bid", 1.0)),
            )
            
            # Step 4: Keywords (if provided)
            keyword_resources = []
            keywords = params.get("keywords", [])
            if keywords:
                keyword_resources = self.add_keywords(
                    client, customer_id,
                    ad_group_resource_name=ad_group_resource,
                    keywords=keywords,
                )
            
            # Step 5: Responsive Search Ad
            ad_resource = self.create_responsive_search_ad(
                client, customer_id,
                ad_group_resource_name=ad_group_resource,
                headlines=params.get("headlines", ["Headline 1", "Headline 2", "Headline 3"]),
                descriptions=params.get("descriptions", ["Description 1", "Description 2"]),
                final_url=params.get("final_url", params.get("destination_url", "https://example.com")),
                path1=params.get("path1", ""),
                path2=params.get("path2", ""),
            )
            
            result = {
                "status": "success",
                "platform": "google",
                "budget_resource": budget_resource,
                "campaign_resource": campaign_resource,
                "ad_group_resource": ad_group_resource,
                "keyword_resources": keyword_resources,
                "ad_resource": ad_resource,
                "message": f"Campaign '{campaign_name}' created successfully on Google Ads (PAUSED). Review and activate when ready.",
            }
            
            logger.info(f"✅ Full Google Ads campaign published: {campaign_name}")
            return result
            
        except GoogleAdsException as e:
            error_msg = str(e)
            logger.error(f"❌ Google Ads campaign publish failed: {error_msg}")
            return {
                "status": "error",
                "platform": "google",
                "message": error_msg,
            }
        except Exception as e:
            logger.error(f"❌ Unexpected error during campaign publish: {e}")
            return {
                "status": "error",
                "platform": "google",
                "message": str(e),
            }

    # -----------------------------------------------------------
    # CAMPAIGN STATUS MANAGEMENT
    # -----------------------------------------------------------

    def update_campaign_status(
        self,
        client: GoogleAdsClient,
        customer_id: str,
        campaign_resource_name: str,
        new_status: str,
    ) -> bool:
        """
        Update campaign status (ENABLED, PAUSED, REMOVED).
        
        Args:
            new_status: "ENABLED", "PAUSED", or "REMOVED"
            
        Returns:
            True if successful
        """
        customer_id = self._get_customer_id(customer_id)
        campaign_service = client.get_service("CampaignService")
        
        operation = client.get_type("CampaignOperation")
        campaign = operation.update
        campaign.resource_name = campaign_resource_name
        
        status_enum = client.enums.CampaignStatusEnum
        status_map = {
            "ENABLED": status_enum.ENABLED,
            "PAUSED": status_enum.PAUSED,
            "REMOVED": status_enum.REMOVED,
        }
        campaign.status = status_map.get(new_status.upper(), status_enum.PAUSED)
        
        # Set the field mask to indicate which field is being updated
        client.copy_from(
            operation.update_mask,
            client.get_type("FieldMask")(paths=["status"]),
        )
        
        campaign_service.mutate_campaigns(
            customer_id=customer_id,
            operations=[operation],
        )
        
        logger.info(f"✅ Campaign status updated to {new_status}: {campaign_resource_name}")
        return True
