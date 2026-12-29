# services/platforms/normalizer.py
"""
The Data Translator.

Takes raw data from any platform (Meta or Google) and converts it into
our universal NormalizedCampaign format that all analysis tools understand.

Example:
    Meta sends:   {"ad_set_name": "Retargeting", "daily_budget": 500}
    Google sends: {"ad_group_name": "Retargeting", "campaign_budget": 500}
    Normalizer:   NormalizedAdGroup(name="Retargeting", daily_budget=500, platform="google")

Our rules engine, insights generator, and trend analysis never deal with
platform differences — they only see the normalized version.
"""

import logging
from typing import Any, Dict, List, Optional

from services.platforms.base import (
    NormalizedCampaign,
    NormalizedAdGroup,
    NormalizedAd,
    NormalizedDailySummary,
    NormalizedAccountInfo,
)

logger = logging.getLogger(__name__)


# =========================================================
# META → NORMALIZED
# =========================================================

class MetaNormalizer:
    """Converts raw Meta (Facebook) API data into normalized format."""

    PLATFORM = "meta"

    # --- Objective Mapping ---
    # Meta uses very specific objective names; we bucket them into 3 stages.
    OBJECTIVE_MAP = {
        # Awareness
        "BRAND_AWARENESS": "AWARENESS",
        "REACH": "AWARENESS",
        "OUTCOME_AWARENESS": "AWARENESS",

        # Consideration
        "LINK_CLICKS": "CONSIDERATION",
        "TRAFFIC": "CONSIDERATION",
        "ENGAGEMENT": "CONSIDERATION",
        "POST_ENGAGEMENT": "CONSIDERATION",
        "VIDEO_VIEWS": "CONSIDERATION",
        "LEAD_GENERATION": "CONSIDERATION",
        "MESSAGES": "CONSIDERATION",
        "OUTCOME_ENGAGEMENT": "CONSIDERATION",
        "OUTCOME_TRAFFIC": "CONSIDERATION",
        "OUTCOME_LEADS": "CONSIDERATION",

        # Conversion
        "CONVERSIONS": "CONVERSION",
        "PRODUCT_CATALOG_SALES": "CONVERSION",
        "OUTCOME_SALES": "CONVERSION",
        "OUTCOME_APP_PROMOTION": "CONVERSION",
    }

    @classmethod
    def normalize_daily_summary(cls, raw: Dict[str, Any]) -> NormalizedDailySummary:
        """Convert a single Meta insight row into a NormalizedDailySummary."""
        # Extract conversions from Meta's nested 'actions' array
        conversions = 0.0
        for action in raw.get("actions", []):
            if action.get("action_type") in (
                "purchase", "lead", "complete_registration",
                "offsite_conversion.fb_pixel_purchase",
                "offsite_conversion.fb_pixel_lead",
            ):
                try:
                    conversions = float(action.get("value") or 0)
                except (ValueError, TypeError):
                    conversions = 0.0
                break

        # Extract conversion value from Meta's 'action_values' array
        conversion_value = 0.0
        for av in raw.get("action_values", []):
            if av.get("action_type") in ("purchase", "offsite_conversion.fb_pixel_purchase"):
                try:
                    conversion_value = float(av.get("value") or 0)
                except (ValueError, TypeError):
                    conversion_value = 0.0
                break

        spend = float(raw.get("spend") or 0)
        impressions = int(raw.get("impressions") or 0)
        clicks = int(raw.get("clicks") or 0)

        return NormalizedDailySummary(
            date=raw.get("date_start", ""),
            spend=spend,
            impressions=impressions,
            clicks=clicks,
            reach=int(raw.get("reach") or 0),
            conversions=conversions,
            conversion_value=conversion_value,
            ctr=float(raw.get("ctr") or 0),
            cpc=float(raw.get("cpc") or 0),
            cpm=float(raw.get("cpm") or 0),
            frequency=float(raw.get("frequency") or 0),
            roas=(conversion_value / spend) if spend > 0 else 0.0,
            cpa=(spend / conversions) if conversions > 0 else 0.0,
            # Meta doesn't have these Google-specific metrics
            quality_score=None,
            search_impression_share=None,
        )

    @classmethod
    def normalize_ad(cls, raw: Dict[str, Any], ad_insights: Dict = None) -> NormalizedAd:
        """Convert a Meta ad dict into a NormalizedAd."""
        a_id = str(raw.get("id", ""))

        # Build daily summaries from insights
        daily = []
        if ad_insights and a_id in ad_insights:
            daily = [cls.normalize_daily_summary(i) for i in ad_insights[a_id]]

        # Extract creative info
        creative = raw.get("creative", {})
        image_url = creative.get("image_url") or creative.get("thumbnail_url")
        video_url = creative.get("video_url")

        return NormalizedAd(
            id=a_id,
            name=raw.get("name", ""),
            status=raw.get("status", ""),
            platform=cls.PLATFORM,
            ad_type=creative.get("object_type", "IMAGE"),
            headlines=[raw.get("name", "")],     # Meta uses the ad name as headline
            descriptions=[creative.get("body", "")],
            image_url=image_url,
            video_url=video_url,
            final_url=creative.get("link_url"),
            daily_summaries=daily,
            audience_demographics=raw.get("audience_demographics", {}),
        )

    @classmethod
    def normalize_ad_group(cls, raw_adset: Dict[str, Any],
                           adset_insights: Dict = None,
                           ad_insights: Dict = None) -> NormalizedAdGroup:
        """Convert a Meta Ad Set into a NormalizedAdGroup."""
        s_id = str(raw_adset.get("id", ""))

        # Daily summaries
        daily = []
        if adset_insights and s_id in adset_insights:
            daily = [cls.normalize_daily_summary(i) for i in adset_insights[s_id]]

        # Normalize child ads
        ads = []
        for raw_ad in raw_adset.get("ads", []):
            ads.append(cls.normalize_ad(raw_ad, ad_insights))

        return NormalizedAdGroup(
            id=s_id,
            name=raw_adset.get("name", ""),
            status=raw_adset.get("status", ""),
            platform=cls.PLATFORM,
            daily_budget=float(raw_adset.get("daily_budget") or 0) if raw_adset.get("daily_budget") else None,
            bid_amount=float(raw_adset.get("bid_amount") or 0) if raw_adset.get("bid_amount") else None,
            targeting=raw_adset.get("targeting", {}),
            ads=ads,
            daily_summaries=daily,
            audience_demographics=raw_adset.get("audience_demographics", {}),
        )

    @classmethod
    def normalize_campaign(cls, raw_campaign: Dict[str, Any],
                           adset_insights: Dict = None,
                           ad_insights: Dict = None) -> NormalizedCampaign:
        """
        Convert a full Meta campaign tree (with nested ad_sets and ads)
        into a NormalizedCampaign.
        """
        c_id = str(raw_campaign.get("id", ""))
        raw_objective = raw_campaign.get("objective", "").upper()

        # Normalize ad groups (Meta ad sets)
        ad_groups = []
        for raw_adset in raw_campaign.get("ad_sets", []):
            ad_groups.append(cls.normalize_ad_group(raw_adset, adset_insights, ad_insights))

        # Normalize campaign-level daily summaries
        daily = []
        for s in raw_campaign.get("daily_summaries", []):
            daily.append(NormalizedDailySummary(
                date=s.get("date", s.get("date_start", "")),
                spend=float(s.get("spend") or 0),
                impressions=int(s.get("impressions") or 0),
                clicks=int(s.get("clicks") or 0),
                reach=int(s.get("reach") or 0),
                conversions=float(s.get("conversions") or s.get("results") or 0),
                conversion_value=0.0,
                ctr=float(s.get("ctr") or 0),
                cpc=float(s.get("cpc") or 0),
                cpm=float(s.get("cpm") or 0),
                frequency=float(s.get("frequency") or 0),
            ))

        return NormalizedCampaign(
            id=c_id,
            name=raw_campaign.get("name", ""),
            status=raw_campaign.get("status", ""),
            platform=cls.PLATFORM,
            objective=cls.OBJECTIVE_MAP.get(raw_objective, "UNKNOWN"),
            campaign_type=raw_objective,  # Keep original for reference
            daily_budget=float(raw_campaign.get("daily_budget") or 0) if raw_campaign.get("daily_budget") else None,
            lifetime_budget=float(raw_campaign.get("lifetime_budget") or 0) if raw_campaign.get("lifetime_budget") else None,
            bidding_strategy=raw_campaign.get("bid_strategy", ""),
            start_time=raw_campaign.get("start_time"),
            end_time=raw_campaign.get("stop_time"),
            ad_groups=ad_groups,
            daily_summaries=daily,
            audience_demographics=raw_campaign.get("audience_demographics", {}),
        )

    @classmethod
    def normalize_campaigns(cls, campaigns: List[Dict[str, Any]],
                            adset_insights: Dict = None,
                            ad_insights: Dict = None) -> List[NormalizedCampaign]:
        """Normalize a list of Meta campaigns (already stitched with ad_sets and ads)."""
        result = []
        for c in campaigns:
            try:
                result.append(cls.normalize_campaign(c, adset_insights, ad_insights))
            except Exception as e:
                logger.warning(f"[MetaNormalizer] Skipping campaign {c.get('id')}: {e}")
        return result


# =========================================================
# GOOGLE → NORMALIZED
# =========================================================

class GoogleNormalizer:
    """Converts raw Google Ads API data into normalized format."""

    PLATFORM = "google"

    # --- Objective Mapping ---
    # Google uses campaign types rather than explicit objectives.
    CAMPAIGN_TYPE_TO_OBJECTIVE = {
        "SEARCH": "CONSIDERATION",
        "DISPLAY": "AWARENESS",
        "VIDEO": "AWARENESS",
        "SHOPPING": "CONVERSION",
        "PERFORMANCE_MAX": "CONVERSION",
        "SMART": "CONVERSION",
        "DEMAND_GEN": "CONSIDERATION",
    }

    @classmethod
    def normalize_daily_summary(cls, raw: Dict[str, Any]) -> NormalizedDailySummary:
        """Convert a Google Ads metrics row into a NormalizedDailySummary."""
        # Google Ads returns cost in micros (1,000,000 = $1.00)
        cost_micros = float(raw.get("cost_micros") or raw.get("cost") or 0)

        # If the value looks like micros (> 1000), convert. Otherwise treat as dollars.
        if cost_micros > 1000:
            spend = cost_micros / 1_000_000
        else:
            spend = float(cost_micros)

        impressions = int(raw.get("impressions") or 0)
        clicks = int(raw.get("clicks") or 0)
        conversions = float(raw.get("conversions") or 0)
        conversion_value = float(raw.get("conversion_value") or raw.get("conversions_value") or 0)

        return NormalizedDailySummary(
            date=raw.get("date", raw.get("segments_date", "")),
            spend=spend,
            impressions=impressions,
            clicks=clicks,
            reach=0,  # Google doesn't provide "reach" in standard reports
            conversions=conversions,
            conversion_value=conversion_value,
            ctr=(clicks / impressions * 100) if impressions > 0 else 0.0,
            cpc=(spend / clicks) if clicks > 0 else 0.0,
            cpm=(spend / impressions * 1000) if impressions > 0 else 0.0,
            frequency=0.0,  # Google doesn't have frequency in standard reports
            roas=(conversion_value / spend) if spend > 0 else 0.0,
            cpa=(spend / conversions) if conversions > 0 else 0.0,
            quality_score=float(raw.get("quality_score") or 0) if raw.get("quality_score") else None,
            search_impression_share=float(raw.get("search_impression_share") or 0) if raw.get("search_impression_share") else None,
        )

    @classmethod
    def normalize_ad(cls, raw: Dict[str, Any], insights: List[Dict] = None) -> NormalizedAd:
        """Convert a Google ad row into a NormalizedAd."""
        a_id = str(raw.get("ad_id") or raw.get("id", ""))

        daily = []
        if insights:
            daily = [cls.normalize_daily_summary(i) for i in insights]

        return NormalizedAd(
            id=a_id,
            name=raw.get("name", f"Ad {a_id}"),
            status=raw.get("status", ""),
            platform=cls.PLATFORM,
            ad_type=raw.get("ad_type", raw.get("type", "RESPONSIVE_SEARCH_AD")),
            headlines=raw.get("headlines", []),
            descriptions=raw.get("descriptions", []),
            image_url=raw.get("image_url"),
            video_url=raw.get("video_url"),
            final_url=(raw.get("final_urls", [None]) or [None])[0],
            daily_summaries=daily,
        )

    @classmethod
    def normalize_ad_group(cls, raw: Dict[str, Any],
                           ads: List[Dict] = None,
                           ad_insights: Dict = None) -> NormalizedAdGroup:
        """Convert a Google Ad Group row into a NormalizedAdGroup."""
        ag_id = str(raw.get("ad_group_id") or raw.get("id", ""))

        # Normalize child ads
        normalized_ads = []
        if ads:
            for ad in ads:
                ad_id = str(ad.get("ad_id") or ad.get("id", ""))
                ad_daily = ad_insights.get(ad_id, []) if ad_insights else []
                normalized_ads.append(cls.normalize_ad(ad, ad_daily))

        # Google stores CPC bids in micros
        cpc_bid = raw.get("cpc_bid_micros")
        if cpc_bid and cpc_bid > 1000:
            cpc_bid = cpc_bid / 1_000_000

        # Daily summaries for the ad group
        daily = []
        for s in raw.get("daily_summaries", []):
            daily.append(cls.normalize_daily_summary(s))

        return NormalizedAdGroup(
            id=ag_id,
            name=raw.get("name", ""),
            status=raw.get("status", ""),
            platform=cls.PLATFORM,
            daily_budget=None,  # Google sets budget at campaign level, not ad group
            bid_amount=float(cpc_bid) if cpc_bid else None,
            targeting=raw.get("targeting", {}),
            ads=normalized_ads,
            daily_summaries=daily,
        )

    @classmethod
    def normalize_campaign(cls, raw: Dict[str, Any],
                           ad_groups: List[Dict] = None,
                           ad_group_ads: Dict = None,
                           ad_insights: Dict = None) -> NormalizedCampaign:
        """Convert a Google campaign into a NormalizedCampaign."""
        c_id = str(raw.get("campaign_id") or raw.get("id", ""))
        campaign_type = raw.get("campaign_type", raw.get("advertising_channel_type", "")).upper()

        # Normalize ad groups
        normalized_ad_groups = []
        if ad_groups:
            for ag in ad_groups:
                ag_id = str(ag.get("ad_group_id") or ag.get("id", ""))
                ag_ads = ad_group_ads.get(ag_id, []) if ad_group_ads else []
                normalized_ad_groups.append(cls.normalize_ad_group(ag, ag_ads, ad_insights))

        # Daily summaries
        daily = []
        for s in raw.get("daily_summaries", []):
            daily.append(cls.normalize_daily_summary(s))

        # Google budget: often in micros
        daily_budget = raw.get("daily_budget") or raw.get("campaign_budget")
        if daily_budget and daily_budget > 1000:
            daily_budget = daily_budget / 1_000_000
        elif daily_budget:
            daily_budget = float(daily_budget)

        return NormalizedCampaign(
            id=c_id,
            name=raw.get("name", ""),
            status=raw.get("status", ""),
            platform=cls.PLATFORM,
            objective=cls.CAMPAIGN_TYPE_TO_OBJECTIVE.get(campaign_type, "UNKNOWN"),
            campaign_type=campaign_type,
            daily_budget=daily_budget,
            lifetime_budget=None,  # Google doesn't have lifetime budgets (uses daily)
            bidding_strategy=raw.get("bidding_strategy", raw.get("bidding_strategy_type", "")),
            start_time=raw.get("start_date"),
            end_time=raw.get("end_date"),
            ad_groups=normalized_ad_groups,
            daily_summaries=daily,
        )

    @classmethod
    def normalize_campaigns(cls, campaigns: List[Dict[str, Any]],
                            ad_groups_by_campaign: Dict = None,
                            ads_by_ad_group: Dict = None,
                            ad_insights: Dict = None) -> List[NormalizedCampaign]:
        """Normalize a list of Google campaigns."""
        result = []
        for c in campaigns:
            try:
                c_id = str(c.get("campaign_id") or c.get("id", ""))
                c_ad_groups = ad_groups_by_campaign.get(c_id, []) if ad_groups_by_campaign else []
                result.append(cls.normalize_campaign(c, c_ad_groups, ads_by_ad_group, ad_insights))
            except Exception as e:
                logger.warning(f"[GoogleNormalizer] Skipping campaign {c.get('id')}: {e}")
        return result


# =========================================================
# CONVENIENCE: Convert normalized data BACK to dict format
# (for passing into existing analysis tools that expect dicts)
# =========================================================

def normalized_campaign_to_dict(campaign: NormalizedCampaign) -> Dict[str, Any]:
    """
    Convert a NormalizedCampaign back to a dict that matches the shape
    the existing rules_engine, insights_generator, and trend_analysis expect.

    This is the key bridge: existing tools read dict keys like
    "daily_summaries", "ad_sets", "name", "status" — we produce
    exactly that shape from any platform's normalized data.
    """
    return {
        "id": campaign.id,
        "name": campaign.name,
        "status": campaign.status,
        "platform": campaign.platform,
        "objective": campaign.objective,
        "campaign_type": campaign.campaign_type,
        "daily_budget": campaign.daily_budget,
        "bidding_strategy": campaign.bidding_strategy,
        "start_time": campaign.start_time,
        "end_time": campaign.end_time,

        # KEY: "ad_sets" is what the existing tools expect
        # We map ad_groups → ad_sets for backward compatibility
        "ad_sets": [
            {
                "id": ag.id,
                "name": ag.name,
                "status": ag.status,
                "platform": ag.platform,
                "daily_budget": ag.daily_budget,
                "targeting": ag.targeting,
                "audience_demographics": ag.audience_demographics,
                "daily_summaries": [_summary_to_dict(s) for s in ag.daily_summaries],
                "ads": [
                    {
                        "id": ad.id,
                        "name": ad.name,
                        "status": ad.status,
                        "platform": ad.platform,
                        "ad_type": ad.ad_type,
                        "headlines": ad.headlines,
                        "descriptions": ad.descriptions,
                        "image_url": ad.image_url,
                        "final_url": ad.final_url,
                        "audience_demographics": ad.audience_demographics,
                        "daily_summaries": [_summary_to_dict(s) for s in ad.daily_summaries],
                    }
                    for ad in ag.ads
                ],
            }
            for ag in campaign.ad_groups
        ],

        "daily_summaries": [_summary_to_dict(s) for s in campaign.daily_summaries],
        "audience_demographics": campaign.audience_demographics,
    }


def _summary_to_dict(s: NormalizedDailySummary) -> Dict[str, Any]:
    """Convert a NormalizedDailySummary to the dict format existing tools expect."""
    d = {
        "date": s.date,
        "date_start": s.date,
        "spend": s.spend,
        "impressions": s.impressions,
        "clicks": s.clicks,
        "reach": s.reach,
        "conversions": s.conversions,
        "results": s.conversions,  # Alias used by some tools
        "conversion_value": s.conversion_value,
        "purchase_value": s.conversion_value,  # Alias used by rules_engine
        "ctr": s.ctr,
        "cpc": s.cpc,
        "cpm": s.cpm,
        "frequency": s.frequency,
        "roas": s.roas,
        "cpa": s.cpa,
    }
    # Include Google-specific fields only when present
    if s.quality_score is not None:
        d["quality_score"] = s.quality_score
    if s.search_impression_share is not None:
        d["search_impression_share"] = s.search_impression_share
    return d


def normalized_campaigns_to_dicts(campaigns: List[NormalizedCampaign]) -> List[Dict[str, Any]]:
    """Convert a list of NormalizedCampaigns to dicts for existing analysis tools."""
    return [normalized_campaign_to_dict(c) for c in campaigns]
