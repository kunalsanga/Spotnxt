# services/platforms/normalizer.py
"""
Data Normalizer — The Universal Translator (Scenario C)

Converts raw platform-specific data (Meta JSON, Google protobuf-style dicts)
into the universal NormalizedCampaign / NormalizedInsight / etc. format that
all analysis tools understand.

This is the key file that eliminates platform-specific logic from:
  - Rules Engine
  - Insights Generator
  - Trend Analysis
  - AI Audit Agent

Example:
    Meta sends:  {"ad_set_name": "Retargeting", "daily_budget": 50000}
    Google sends: {"ad_group.name": "Retargeting", "campaign_budget.amount_micros": 50000000}
    Normalizer:  NormalizedAdGroup(name="Retargeting", budget=500.0, platform="meta"|"google")
"""

import logging
from typing import Any, Dict, List, Optional
from services.platforms.base import (
    NormalizedCampaign,
    NormalizedAdGroup,
    NormalizedAd,
    NormalizedInsight,
    NormalizedCreative,
    TrackingStatus,
)

log = logging.getLogger("platform_normalizer")


# =============================================================================
# META → NORMALIZED
# =============================================================================

class MetaNormalizer:
    """Translates raw Meta (Facebook) API data into universal format."""
    
    PLATFORM = "meta"
    
    # Meta objective → unified campaign type mapping
    _OBJECTIVE_TO_TYPE = {
        "OUTCOME_TRAFFIC": "TRAFFIC",
        "OUTCOME_LEADS": "LEADS",
        "OUTCOME_SALES": "SALES",
        "OUTCOME_AWARENESS": "AWARENESS",
        "OUTCOME_ENGAGEMENT": "ENGAGEMENT",
        "OUTCOME_APP_PROMOTION": "APP_PROMOTION",
    }
    
    @classmethod
    def normalize_campaign(cls, raw: Dict[str, Any], internal_id: int = None) -> NormalizedCampaign:
        """Convert a single Meta campaign dict to NormalizedCampaign."""
        objective = raw.get("objective", "UNKNOWN")
        
        # Meta budget can be at campaign level (CBO) or ad set level (ABO)
        daily_budget = float(raw.get("daily_budget", 0)) / 100  # Meta stores in cents
        lifetime_budget = float(raw.get("lifetime_budget", 0)) / 100
        
        budget = daily_budget if daily_budget > 0 else lifetime_budget
        budget_type = "DAILY" if daily_budget > 0 else "LIFETIME"
        
        return NormalizedCampaign(
            platform=cls.PLATFORM,
            platform_id=raw.get("id", ""),
            internal_id=internal_id,
            name=raw.get("name", ""),
            status=raw.get("status", "UNKNOWN"),
            objective=objective,
            campaign_type=cls._OBJECTIVE_TO_TYPE.get(objective, objective),
            budget=budget,
            budget_type=budget_type,
            bidding_strategy=raw.get("bid_strategy", "LOWEST_COST_WITHOUT_CAP"),
            start_date=raw.get("start_time"),
            end_date=raw.get("end_time"),
            extra={
                "special_ad_categories": raw.get("special_ad_categories", []),
                "campaign_budget_optimization": raw.get("campaign_budget_optimization", False),
                "budget_optimization_type": raw.get("budget_optimization_type", "ABO"),
            }
        )
    
    @classmethod
    def normalize_campaigns(cls, raw_list: List[Dict[str, Any]]) -> List[NormalizedCampaign]:
        """Batch convert Meta campaigns."""
        return [cls.normalize_campaign(r) for r in raw_list]
    
    @classmethod
    def normalize_ad_group(cls, raw: Dict[str, Any], internal_id: int = None) -> NormalizedAdGroup:
        """Convert Meta Ad Set → NormalizedAdGroup."""
        daily_budget = float(raw.get("daily_budget", 0)) / 100
        
        return NormalizedAdGroup(
            platform=cls.PLATFORM,
            platform_id=raw.get("id", ""),
            internal_id=internal_id,
            campaign_platform_id=raw.get("campaign_id", ""),
            name=raw.get("name", ""),
            status=raw.get("status", "UNKNOWN"),
            budget=daily_budget,
            optimization_goal=raw.get("optimization_goal", ""),
            targeting=raw.get("targeting", {}),
            extra={
                "billing_event": raw.get("billing_event", ""),
                "bid_strategy": raw.get("bid_strategy", ""),
                "promoted_object": raw.get("promoted_object", {}),
            }
        )
    
    @classmethod
    def normalize_ad_groups(cls, raw_list: List[Dict[str, Any]]) -> List[NormalizedAdGroup]:
        return [cls.normalize_ad_group(r) for r in raw_list]
    
    @classmethod
    def normalize_ad(cls, raw: Dict[str, Any], internal_id: int = None) -> NormalizedAd:
        """Convert Meta Ad → NormalizedAd."""
        creative = raw.get("creative", {}) or {}
        
        return NormalizedAd(
            platform=cls.PLATFORM,
            platform_id=raw.get("id", ""),
            internal_id=internal_id,
            ad_group_platform_id=raw.get("adset_id", ""),
            name=raw.get("name", ""),
            status=raw.get("status", "UNKNOWN"),
            ad_type="IMAGE",  # Meta default; could be VIDEO/CAROUSEL
            headlines=[creative.get("title", "")],
            descriptions=[creative.get("body", "")],
            destination_url=(creative.get("object_story_spec", {}) or {}).get("link_data", {}).get("link", ""),
            image_url=creative.get("image_url", ""),
            extra={
                "creative_id": creative.get("id", ""),
                "image_hash": creative.get("image_hash", ""),
            }
        )
    
    @classmethod
    def normalize_ads(cls, raw_list: List[Dict[str, Any]]) -> List[NormalizedAd]:
        return [cls.normalize_ad(r) for r in raw_list]
    
    @classmethod
    def normalize_insight(cls, raw: Dict[str, Any]) -> NormalizedInsight:
        """Convert Meta Insights API response → NormalizedInsight."""
        spend = float(raw.get("spend", 0))
        
        # Parse conversions from actions list
        conversions = 0.0
        revenue = 0.0
        actions = raw.get("actions", [])
        if actions and isinstance(actions, list):
            for action in actions:
                action_type = action.get("action_type", "")
                if action_type in ("purchase", "offsite_conversion.fb_pixel_purchase"):
                    conversions = float(action.get("value", 0))
                    break
        
        action_values = raw.get("action_values", [])
        if action_values and isinstance(action_values, list):
            for av in action_values:
                if av.get("action_type", "") in ("purchase", "offsite_conversion.fb_pixel_purchase"):
                    revenue = float(av.get("value", 0))
                    break
        
        roas = (revenue / spend) if spend > 0 else 0.0
        
        return NormalizedInsight(
            platform=cls.PLATFORM,
            campaign_platform_id=raw.get("campaign_id", ""),
            ad_group_platform_id=raw.get("adset_id", ""),
            ad_platform_id=raw.get("ad_id", ""),
            date=raw.get("date_start", ""),
            spend=spend,
            impressions=int(raw.get("impressions", 0)),
            clicks=int(raw.get("clicks", 0)),
            reach=int(raw.get("reach", 0)),
            conversions=conversions,
            revenue=revenue,
            ctr=float(raw.get("ctr", 0)),
            cpc=float(raw.get("cpc", 0)),
            cpm=float(raw.get("cpm", 0)),
            cpa=float(raw.get("cost_per_action_type", [{}])[0].get("value", 0)) if raw.get("cost_per_action_type") else 0.0,
            roas=roas,
            frequency=float(raw.get("frequency", 0)),
        )
    
    @classmethod
    def normalize_insights(cls, raw_list: List[Dict[str, Any]]) -> List[NormalizedInsight]:
        return [cls.normalize_insight(r) for r in raw_list]


# =============================================================================
# GOOGLE → NORMALIZED
# =============================================================================

class GoogleNormalizer:
    """Translates raw Google Ads API data into universal format."""
    
    PLATFORM = "google"
    
    # Google campaign type → unified type mapping
    _CAMPAIGN_TYPE_MAP = {
        "SEARCH": "SEARCH",
        "DISPLAY": "DISPLAY",
        "VIDEO": "VIDEO",
        "SHOPPING": "SHOPPING",
        "PERFORMANCE_MAX": "PERFORMANCE_MAX",
        "DEMAND_GEN": "DEMAND_GEN",
        "APP": "APP_PROMOTION",
    }
    
    @classmethod
    def normalize_campaign(cls, raw: Dict[str, Any], internal_id: int = None) -> NormalizedCampaign:
        """
        Convert Google Ads campaign data → NormalizedCampaign.
        
        Google data uses nested structures like:
            campaign.name, campaign.status, campaign.id
            campaign_budget.amount_micros (1 dollar = 1,000,000 micros)
        """
        # Google API returns budget in micros (1 dollar = 1,000,000)
        budget_micros = float(raw.get("budget_amount_micros", raw.get("daily_budget", 0) * 1_000_000))
        budget = budget_micros / 1_000_000
        
        campaign_type = raw.get("campaign_type", raw.get("advertising_channel_type", "UNKNOWN"))
        status = raw.get("status", "UNKNOWN")
        
        # Google uses ENABLED/PAUSED/REMOVED instead of Meta's ACTIVE/PAUSED
        status_map = {"ENABLED": "ACTIVE", "PAUSED": "PAUSED", "REMOVED": "REMOVED"}
        normalized_status = status_map.get(status, status)
        
        return NormalizedCampaign(
            platform=cls.PLATFORM,
            platform_id=str(raw.get("campaign_id", raw.get("id", ""))),
            internal_id=internal_id,
            name=raw.get("name", ""),
            status=normalized_status,
            objective=campaign_type,  # Google doesn't have "objectives" — campaign type serves this role
            campaign_type=cls._CAMPAIGN_TYPE_MAP.get(campaign_type, campaign_type),
            budget=budget,
            budget_type="DAILY",  # Google always uses daily budgets
            bidding_strategy=raw.get("bidding_strategy_type", raw.get("bidding_strategy", "")),
            start_date=raw.get("start_date"),
            end_date=raw.get("end_date"),
            extra={
                "advertising_channel_type": campaign_type,
                "advertising_channel_sub_type": raw.get("advertising_channel_sub_type", ""),
            }
        )
    
    @classmethod
    def normalize_campaigns(cls, raw_list: List[Dict[str, Any]]) -> List[NormalizedCampaign]:
        return [cls.normalize_campaign(r) for r in raw_list]
    
    @classmethod
    def normalize_ad_group(cls, raw: Dict[str, Any], internal_id: int = None) -> NormalizedAdGroup:
        """Convert Google Ad Group → NormalizedAdGroup."""
        cpc_bid_micros = float(raw.get("cpc_bid_micros", 0))
        budget = cpc_bid_micros / 1_000_000
        
        status = raw.get("status", "UNKNOWN")
        status_map = {"ENABLED": "ACTIVE", "PAUSED": "PAUSED", "REMOVED": "REMOVED"}
        
        return NormalizedAdGroup(
            platform=cls.PLATFORM,
            platform_id=str(raw.get("ad_group_id", raw.get("id", ""))),
            internal_id=internal_id,
            campaign_platform_id=str(raw.get("campaign_id", "")),
            name=raw.get("name", ""),
            status=status_map.get(status, status),
            budget=budget,
            optimization_goal=raw.get("type", ""),  # Google ad group type
            targeting=raw.get("targeting", {}),
            extra={
                "ad_group_type": raw.get("type", ""),
                "cpc_bid_micros": cpc_bid_micros,
            }
        )
    
    @classmethod
    def normalize_ad_groups(cls, raw_list: List[Dict[str, Any]]) -> List[NormalizedAdGroup]:
        return [cls.normalize_ad_group(r) for r in raw_list]
    
    @classmethod
    def normalize_ad(cls, raw: Dict[str, Any], internal_id: int = None) -> NormalizedAd:
        """Convert Google Ad → NormalizedAd."""
        status = raw.get("status", "UNKNOWN")
        status_map = {"ENABLED": "ACTIVE", "PAUSED": "PAUSED", "REMOVED": "REMOVED"}
        
        headlines = raw.get("headlines", [])
        descriptions = raw.get("descriptions", [])
        final_urls = raw.get("final_urls", [])
        
        # Handle both list-of-strings and list-of-dicts (Google API returns {text: "..."})
        if headlines and isinstance(headlines[0], dict):
            headlines = [h.get("text", "") for h in headlines]
        if descriptions and isinstance(descriptions[0], dict):
            descriptions = [d.get("text", "") for d in descriptions]
        
        return NormalizedAd(
            platform=cls.PLATFORM,
            platform_id=str(raw.get("ad_id", raw.get("id", ""))),
            internal_id=internal_id,
            ad_group_platform_id=str(raw.get("ad_group_id", "")),
            name=raw.get("name", f"Ad {raw.get('ad_id', '')}"),
            status=status_map.get(status, status),
            ad_type=raw.get("ad_type", raw.get("type", "RESPONSIVE_SEARCH_AD")),
            headlines=headlines,
            descriptions=descriptions,
            destination_url=final_urls[0] if final_urls else "",
            extra={
                "final_urls": final_urls,
                "display_url": raw.get("display_url", ""),
                "path1": raw.get("path1", ""),
                "path2": raw.get("path2", ""),
            }
        )
    
    @classmethod
    def normalize_ads(cls, raw_list: List[Dict[str, Any]]) -> List[NormalizedAd]:
        return [cls.normalize_ad(r) for r in raw_list]
    
    @classmethod
    def normalize_insight(cls, raw: Dict[str, Any]) -> NormalizedInsight:
        """
        Convert Google Ads metrics → NormalizedInsight.
        
        Google returns cost in micros (1,000,000 = $1.00) and allows
        fractional conversions.
        """
        cost_micros = float(raw.get("cost_micros", 0))
        spend = cost_micros / 1_000_000
        
        impressions = int(raw.get("impressions", 0))
        clicks = int(raw.get("clicks", 0))
        conversions = float(raw.get("conversions", 0))
        conversion_value = float(raw.get("conversions_value", raw.get("conversion_value", 0)))
        
        ctr = (clicks / impressions * 100) if impressions > 0 else 0.0
        cpc = (spend / clicks) if clicks > 0 else 0.0
        cpm = (spend / impressions * 1000) if impressions > 0 else 0.0
        cpa = (spend / conversions) if conversions > 0 else 0.0
        roas = (conversion_value / spend) if spend > 0 else 0.0
        
        return NormalizedInsight(
            platform=cls.PLATFORM,
            campaign_platform_id=str(raw.get("campaign_id", "")),
            ad_group_platform_id=str(raw.get("ad_group_id", "")),
            ad_platform_id=str(raw.get("ad_id", "")),
            date=raw.get("date", raw.get("segments.date", "")),
            spend=spend,
            impressions=impressions,
            clicks=clicks,
            reach=0,  # Google doesn't directly report reach at this level
            conversions=conversions,
            revenue=conversion_value,
            ctr=ctr,
            cpc=cpc,
            cpm=cpm,
            cpa=cpa,
            roas=roas,
            quality_score=raw.get("quality_score", raw.get("historical_quality_score")),
            impression_share=raw.get("search_impression_share"),
            extra={
                "interaction_rate": raw.get("interaction_rate"),
                "view_through_conversions": raw.get("view_through_conversions"),
                "average_position": raw.get("average_position"),
            }
        )
    
    @classmethod
    def normalize_insights(cls, raw_list: List[Dict[str, Any]]) -> List[NormalizedInsight]:
        return [cls.normalize_insight(r) for r in raw_list]


# =============================================================================
# CONVENIENCE: Auto-select normalizer by platform name
# =============================================================================

def get_normalizer(platform: str):
    """Return the correct normalizer class based on platform name."""
    normalizers = {
        "meta": MetaNormalizer,
        "google": GoogleNormalizer,
    }
    normalizer = normalizers.get(platform.lower())
    if not normalizer:
        raise ValueError(f"Unknown platform: '{platform}'. Supported: {list(normalizers.keys())}")
    return normalizer


def normalize_campaigns(platform: str, raw_list: List[Dict[str, Any]]) -> List[NormalizedCampaign]:
    """Convenience: normalize a list of campaigns for any platform."""
    return get_normalizer(platform).normalize_campaigns(raw_list)


def normalize_insights(platform: str, raw_list: List[Dict[str, Any]]) -> List[NormalizedInsight]:
    """Convenience: normalize a list of insights for any platform."""
    return get_normalizer(platform).normalize_insights(raw_list)
