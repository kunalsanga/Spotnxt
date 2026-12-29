# services/platforms/google/api.py
"""
Google Ads API Client.

Communicates with Google's servers using the official google-ads Python SDK.
Handles fetching campaigns, ad groups, ads, performance metrics,
Quality Score, Impression Share, and Search Terms reports.

Key differences from Meta:
- Meta uses simple REST/HTTP requests. Google uses gRPC + their Python SDK.
- Google uses GAQL (Google Ads Query Language) for all data queries.
- Google has "Ad Groups" instead of Meta's "Ad Sets".
- Budgets are set at the Campaign level, not the Ad Set level.
- Google returns costs in micros (1,000,000 = $1.00).
"""

import logging
from typing import Any, Dict, List, Optional
from datetime import datetime, timedelta

from google.ads.googleads.client import GoogleAdsClient
from google.ads.googleads.errors import GoogleAdsException

from services.platforms.google.auth import build_google_ads_client

logger = logging.getLogger(__name__)


class GoogleAdsApiService:
    """
    Google Ads API client. All data fetching goes through GAQL queries.
    """

    # -----------------------------------------------------------
    # INTERNAL HELPERS
    # -----------------------------------------------------------

    def _get_client(self, credentials: Dict[str, Any]) -> GoogleAdsClient:
        """Build a GoogleAdsClient from credentials dict."""
        return build_google_ads_client(
            refresh_token=credentials.get("refresh_token", ""),
            customer_id=credentials.get("customer_id"),
            login_customer_id=credentials.get("login_customer_id"),
        )

    def _get_customer_id(self, account_id: str) -> str:
        """Ensure customer ID has no dashes."""
        return account_id.replace("-", "")

    def _execute_query(
        self,
        client: GoogleAdsClient,
        customer_id: str,
        query: str,
    ) -> list:
        """
        Execute a GAQL query and return all result rows.
        Handles pagination automatically.
        """
        customer_id = self._get_customer_id(customer_id)
        ga_service = client.get_service("GoogleAdsService")
        
        try:
            response = ga_service.search(customer_id=customer_id, query=query)
            return list(response)
        except GoogleAdsException as e:
            logger.error(f"Google Ads API error for customer {customer_id}: {str(e)}")
            raise
        except Exception as e:
            logger.error(f"Unexpected API error for customer {customer_id}: {str(e)}")
            raise

    def _micros_to_dollars(self, micros: int) -> float:
        """Convert Google's micro-currency to standard currency units."""
        return micros / 1_000_000 if micros else 0.0

    # -----------------------------------------------------------
    # ACCOUNT INFO
    # -----------------------------------------------------------

    def get_account_info(
        self, client: GoogleAdsClient, customer_id: str
    ) -> Dict[str, Any]:
        """Fetch basic account details — name, currency, timezone."""
        query = """
            SELECT
                customer.id,
                customer.descriptive_name,
                customer.currency_code,
                customer.time_zone,
                customer.status
            FROM customer
            LIMIT 1
        """
        rows = self._execute_query(client, customer_id, query)
        
        if not rows:
            return {"name": f"Account {customer_id}", "currency": "USD", "timezone": "UTC"}
        
        row = rows[0]
        return {
            "id": str(row.customer.id),
            "name": row.customer.descriptive_name or f"Account {customer_id}",
            "currency": row.customer.currency_code or "USD",
            "timezone": row.customer.time_zone or "UTC",
            "status": row.customer.status.name if row.customer.status else "UNKNOWN",
        }

    # -----------------------------------------------------------
    # CAMPAIGNS
    # -----------------------------------------------------------

    def get_campaigns(
        self, client: GoogleAdsClient, customer_id: str,
        status_filter: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Fetch all campaigns with their settings.
        
        Returns list of dicts with: id, name, status, campaign_type,
        bidding_strategy, daily_budget, start_date, end_date.
        """
        where_clause = ""
        if status_filter:
            where_clause = f"WHERE campaign.status = '{status_filter}'"

        query = f"""
            SELECT
                campaign.id,
                campaign.name,
                campaign.status,
                campaign.advertising_channel_type,
                campaign.bidding_strategy_type,
                campaign.start_date,
                campaign.end_date,
                campaign_budget.amount_micros,
                campaign_budget.delivery_method
            FROM campaign
            {where_clause}
            ORDER BY campaign.id
        """
        rows = self._execute_query(client, customer_id, query)
        
        campaigns = []
        for row in rows:
            campaigns.append({
                "campaign_id": str(row.campaign.id),
                "id": str(row.campaign.id),
                "name": row.campaign.name,
                "status": row.campaign.status.name,
                "campaign_type": row.campaign.advertising_channel_type.name,
                "advertising_channel_type": row.campaign.advertising_channel_type.name,
                "bidding_strategy_type": row.campaign.bidding_strategy_type.name if row.campaign.bidding_strategy_type else "",
                "daily_budget": self._micros_to_dollars(row.campaign_budget.amount_micros) if row.campaign_budget.amount_micros else 0.0,
                "start_date": row.campaign.start_date,
                "end_date": row.campaign.end_date,
                "daily_summaries": [],  # Will be populated by get_campaign_performance
            })
        
        logger.info(f"✅ Fetched {len(campaigns)} campaigns for customer {customer_id}")
        return campaigns

    # -----------------------------------------------------------
    # AD GROUPS (Google's equivalent of Meta's Ad Sets)
    # -----------------------------------------------------------

    def get_ad_groups(
        self, client: GoogleAdsClient, customer_id: str,
        campaign_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Fetch ad groups, optionally filtered by campaign.
        
        Returns list of dicts with: id, name, status, campaign_id, cpc_bid.
        """
        where_clause = ""
        if campaign_id:
            where_clause = f"WHERE campaign.id = {campaign_id}"

        query = f"""
            SELECT
                ad_group.id,
                ad_group.name,
                ad_group.status,
                ad_group.cpc_bid_micros,
                ad_group.type,
                campaign.id
            FROM ad_group
            {where_clause}
            ORDER BY ad_group.id
        """
        rows = self._execute_query(client, customer_id, query)
        
        ad_groups = []
        for row in rows:
            ad_groups.append({
                "ad_group_id": str(row.ad_group.id),
                "id": str(row.ad_group.id),
                "name": row.ad_group.name,
                "status": row.ad_group.status.name,
                "campaign_id": str(row.campaign.id),
                "cpc_bid_micros": row.ad_group.cpc_bid_micros,
                "ad_group_type": row.ad_group.type_.name if row.ad_group.type_ else "",
                "daily_summaries": [],
            })
        
        logger.info(f"✅ Fetched {len(ad_groups)} ad groups for customer {customer_id}")
        return ad_groups

    # -----------------------------------------------------------
    # ADS
    # -----------------------------------------------------------

    def get_ads(
        self, client: GoogleAdsClient, customer_id: str,
        ad_group_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Fetch ads with their creative content.
        Google Responsive Search Ads have multiple headlines and descriptions.
        """
        where_clause = ""
        if ad_group_id:
            where_clause = f"WHERE ad_group.id = {ad_group_id}"

        query = f"""
            SELECT
                ad_group_ad.ad.id,
                ad_group_ad.ad.name,
                ad_group_ad.ad.type,
                ad_group_ad.ad.final_urls,
                ad_group_ad.ad.responsive_search_ad.headlines,
                ad_group_ad.ad.responsive_search_ad.descriptions,
                ad_group_ad.status,
                ad_group.id,
                campaign.id
            FROM ad_group_ad
            {where_clause}
            ORDER BY ad_group_ad.ad.id
        """
        rows = self._execute_query(client, customer_id, query)
        
        ads = []
        for row in rows:
            ad = row.ad_group_ad.ad
            
            # Extract headlines and descriptions from Responsive Search Ads
            headlines = []
            descriptions = []
            
            if ad.responsive_search_ad:
                headlines = [h.text for h in (ad.responsive_search_ad.headlines or [])]
                descriptions = [d.text for d in (ad.responsive_search_ad.descriptions or [])]

            ads.append({
                "ad_id": str(ad.id),
                "id": str(ad.id),
                "name": ad.name or f"Ad {ad.id}",
                "status": row.ad_group_ad.status.name,
                "ad_type": ad.type_.name if ad.type_ else "UNKNOWN",
                "headlines": headlines,
                "descriptions": descriptions,
                "final_urls": list(ad.final_urls) if ad.final_urls else [],
                "ad_group_id": str(row.ad_group.id),
                "campaign_id": str(row.campaign.id),
            })
        
        logger.info(f"✅ Fetched {len(ads)} ads for customer {customer_id}")
        return ads

    # -----------------------------------------------------------
    # PERFORMANCE METRICS
    # -----------------------------------------------------------

    def get_campaign_performance(
        self, client: GoogleAdsClient, customer_id: str,
        campaign_id: Optional[str] = None,
        days_back: int = 30,
    ) -> Dict[str, List[Dict[str, Any]]]:
        """
        Fetch daily performance metrics for campaigns.
        
        Returns:
            Dict keyed by campaign_id, each containing a list of daily metric dicts.
        """
        date_from = (datetime.now() - timedelta(days=days_back)).strftime("%Y-%m-%d")
        date_to = datetime.now().strftime("%Y-%m-%d")
        
        where_clause = f"WHERE segments.date BETWEEN '{date_from}' AND '{date_to}'"
        if campaign_id:
            where_clause += f" AND campaign.id = {campaign_id}"

        query = f"""
            SELECT
                campaign.id,
                segments.date,
                metrics.cost_micros,
                metrics.impressions,
                metrics.clicks,
                metrics.conversions,
                metrics.conversions_value,
                metrics.ctr,
                metrics.average_cpc,
                metrics.cost_per_conversion,
                metrics.search_impression_share
            FROM campaign
            {where_clause}
            ORDER BY segments.date
        """
        rows = self._execute_query(client, customer_id, query)
        
        results = {}
        for row in rows:
            c_id = str(row.campaign.id)
            if c_id not in results:
                results[c_id] = []
            
            spend = self._micros_to_dollars(row.metrics.cost_micros)
            imps = row.metrics.impressions
            clicks = row.metrics.clicks
            conversions = row.metrics.conversions
            conv_value = row.metrics.conversions_value

            results[c_id].append({
                "date": row.segments.date,
                "cost_micros": row.metrics.cost_micros,
                "cost": spend,
                "impressions": imps,
                "clicks": clicks,
                "conversions": conversions,
                "conversion_value": conv_value,
                "ctr": row.metrics.ctr * 100 if row.metrics.ctr else 0.0,  # Convert to percentage
                "cpc": self._micros_to_dollars(row.metrics.average_cpc) if row.metrics.average_cpc else 0.0,
                "cpm": (spend / imps * 1000) if imps > 0 else 0.0,
                "roas": (conv_value / spend) if spend > 0 else 0.0,
                "cpa": (spend / conversions) if conversions > 0 else 0.0,
                "search_impression_share": row.metrics.search_impression_share if row.metrics.search_impression_share else None,
            })
        
        total_days = sum(len(v) for v in results.values())
        logger.info(f"✅ Fetched {total_days} daily metric rows across {len(results)} campaigns")
        return results

    def get_ad_group_performance(
        self, client: GoogleAdsClient, customer_id: str,
        days_back: int = 30,
    ) -> Dict[str, List[Dict[str, Any]]]:
        """
        Fetch daily performance metrics for ad groups.
        Returns dict keyed by ad_group_id.
        """
        date_from = (datetime.now() - timedelta(days=days_back)).strftime("%Y-%m-%d")
        date_to = datetime.now().strftime("%Y-%m-%d")

        query = f"""
            SELECT
                ad_group.id,
                segments.date,
                metrics.cost_micros,
                metrics.impressions,
                metrics.clicks,
                metrics.conversions,
                metrics.conversions_value
            FROM ad_group
            WHERE segments.date BETWEEN '{date_from}' AND '{date_to}'
            ORDER BY segments.date
        """
        rows = self._execute_query(client, customer_id, query)
        
        results = {}
        for row in rows:
            ag_id = str(row.ad_group.id)
            if ag_id not in results:
                results[ag_id] = []
            
            spend = self._micros_to_dollars(row.metrics.cost_micros)
            imps = row.metrics.impressions
            clicks = row.metrics.clicks
            
            results[ag_id].append({
                "date": row.segments.date,
                "cost": spend,
                "impressions": imps,
                "clicks": clicks,
                "conversions": row.metrics.conversions,
                "conversion_value": row.metrics.conversions_value,
                "ctr": (clicks / imps * 100) if imps > 0 else 0.0,
                "cpc": (spend / clicks) if clicks > 0 else 0.0,
                "cpm": (spend / imps * 1000) if imps > 0 else 0.0,
            })
        
        return results

    def get_ad_performance(
        self, client: GoogleAdsClient, customer_id: str,
        days_back: int = 30,
    ) -> Dict[str, List[Dict[str, Any]]]:
        """
        Fetch daily performance metrics for individual ads.
        Returns dict keyed by ad_id.
        """
        date_from = (datetime.now() - timedelta(days=days_back)).strftime("%Y-%m-%d")
        date_to = datetime.now().strftime("%Y-%m-%d")

        query = f"""
            SELECT
                ad_group_ad.ad.id,
                segments.date,
                metrics.cost_micros,
                metrics.impressions,
                metrics.clicks,
                metrics.conversions,
                metrics.conversions_value
            FROM ad_group_ad
            WHERE segments.date BETWEEN '{date_from}' AND '{date_to}'
            ORDER BY segments.date
        """
        rows = self._execute_query(client, customer_id, query)
        
        results = {}
        for row in rows:
            a_id = str(row.ad_group_ad.ad.id)
            if a_id not in results:
                results[a_id] = []
            
            spend = self._micros_to_dollars(row.metrics.cost_micros)
            imps = row.metrics.impressions
            clicks = row.metrics.clicks
            
            results[a_id].append({
                "date": row.segments.date,
                "cost": spend,
                "impressions": imps,
                "clicks": clicks,
                "conversions": row.metrics.conversions,
                "conversion_value": row.metrics.conversions_value,
                "ctr": (clicks / imps * 100) if imps > 0 else 0.0,
                "cpc": (spend / clicks) if clicks > 0 else 0.0,
            })
        
        return results

    # -----------------------------------------------------------
    # GOOGLE-SPECIFIC: QUALITY SCORE
    # -----------------------------------------------------------

    def get_keyword_quality_scores(
        self, client: GoogleAdsClient, customer_id: str,
    ) -> List[Dict[str, Any]]:
        """
        Fetch Quality Score breakdown for all keywords.
        Google gives each keyword a score from 1-10 based on three factors:
        - Expected click-through rate
        - Ad relevance
        - Landing page experience
        
        Higher Quality Score = lower CPC + better ad position.
        """
        query = """
            SELECT
                ad_group.id,
                ad_group.name,
                ad_group_criterion.keyword.text,
                ad_group_criterion.keyword.match_type,
                ad_group_criterion.quality_info.quality_score,
                ad_group_criterion.quality_info.creative_quality_score,
                ad_group_criterion.quality_info.search_predicted_ctr,
                ad_group_criterion.quality_info.post_click_quality_score,
                campaign.id,
                campaign.name
            FROM keyword_view
            WHERE ad_group_criterion.status != 'REMOVED'
            ORDER BY ad_group_criterion.quality_info.quality_score ASC
        """
        rows = self._execute_query(client, customer_id, query)
        
        keywords = []
        for row in rows:
            qi = row.ad_group_criterion.quality_info
            keywords.append({
                "keyword": row.ad_group_criterion.keyword.text,
                "match_type": row.ad_group_criterion.keyword.match_type.name,
                "quality_score": qi.quality_score if qi.quality_score else 0,
                "creative_quality": qi.creative_quality_score.name if qi.creative_quality_score else "UNSPECIFIED",
                "expected_ctr": qi.search_predicted_ctr.name if qi.search_predicted_ctr else "UNSPECIFIED",
                "landing_page_experience": qi.post_click_quality_score.name if qi.post_click_quality_score else "UNSPECIFIED",
                "ad_group_id": str(row.ad_group.id),
                "ad_group_name": row.ad_group.name,
                "campaign_id": str(row.campaign.id),
                "campaign_name": row.campaign.name,
            })
        
        logger.info(f"✅ Fetched Quality Scores for {len(keywords)} keywords")
        return keywords

    # -----------------------------------------------------------
    # GOOGLE-SPECIFIC: SEARCH TERMS REPORT
    # -----------------------------------------------------------

    def get_search_terms(
        self, client: GoogleAdsClient, customer_id: str,
        days_back: int = 30,
    ) -> List[Dict[str, Any]]:
        """
        Fetch the Search Terms report — shows actual queries people typed
        that triggered your ads.
        
        This is critical for:
        - Finding wasted spend on irrelevant searches
        - Discovering new keyword opportunities
        - Suggesting negative keywords
        """
        date_from = (datetime.now() - timedelta(days=days_back)).strftime("%Y-%m-%d")
        date_to = datetime.now().strftime("%Y-%m-%d")

        query = f"""
            SELECT
                search_term_view.search_term,
                search_term_view.status,
                campaign.id,
                campaign.name,
                ad_group.id,
                ad_group.name,
                metrics.impressions,
                metrics.clicks,
                metrics.cost_micros,
                metrics.conversions,
                metrics.conversions_value
            FROM search_term_view
            WHERE segments.date BETWEEN '{date_from}' AND '{date_to}'
            ORDER BY metrics.cost_micros DESC
            LIMIT 500
        """
        rows = self._execute_query(client, customer_id, query)
        
        terms = []
        for row in rows:
            spend = self._micros_to_dollars(row.metrics.cost_micros)
            clicks = row.metrics.clicks
            conversions = row.metrics.conversions
            
            terms.append({
                "search_term": row.search_term_view.search_term,
                "status": row.search_term_view.status.name,
                "campaign_id": str(row.campaign.id),
                "campaign_name": row.campaign.name,
                "ad_group_id": str(row.ad_group.id),
                "ad_group_name": row.ad_group.name,
                "impressions": row.metrics.impressions,
                "clicks": clicks,
                "spend": spend,
                "conversions": conversions,
                "conversion_value": row.metrics.conversions_value,
                "cpc": (spend / clicks) if clicks > 0 else 0.0,
                "cpa": (spend / conversions) if conversions > 0 else 0.0,
            })
        
        logger.info(f"✅ Fetched {len(terms)} search terms")
        return terms

    # -----------------------------------------------------------
    # FULL ACCOUNT DATA (Combined fetch — similar to Meta's fetch_full_account_data)
    # -----------------------------------------------------------

    def fetch_full_account_data(
        self, client: GoogleAdsClient, customer_id: str,
        days_back: int = 30,
    ) -> Dict[str, Any]:
        """
        Fetch everything for an account in one orchestrated call:
        - Account info
        - Campaigns + daily metrics
        - Ad Groups + daily metrics
        - Ads + daily metrics
        
        Returns a structured dict similar to Meta's fetch_full_account_data.
        """
        logger.info(f"--- Starting full Google Ads data fetch for customer {customer_id} ---")
        
        # 1. Account info
        account_info = self.get_account_info(client, customer_id)
        
        # 2. Campaigns
        campaigns = self.get_campaigns(client, customer_id)
        
        # 3. Ad Groups
        ad_groups = self.get_ad_groups(client, customer_id)
        
        # 4. Ads
        ads = self.get_ads(client, customer_id)
        
        # 5. Performance metrics
        campaign_metrics = self.get_campaign_performance(client, customer_id, days_back=days_back)
        ad_group_metrics = self.get_ad_group_performance(client, customer_id, days_back=days_back)
        ad_metrics = self.get_ad_performance(client, customer_id, days_back=days_back)
        
        # Attach daily summaries to campaigns
        for c in campaigns:
            c_id = c["campaign_id"]
            c["daily_summaries"] = campaign_metrics.get(c_id, [])
        
        # Attach daily summaries to ad groups
        for ag in ad_groups:
            ag_id = ag["ad_group_id"]
            ag["daily_summaries"] = ad_group_metrics.get(ag_id, [])
        
        logger.info(
            f"✅ Full data fetch complete: "
            f"{len(campaigns)} campaigns, {len(ad_groups)} ad groups, {len(ads)} ads"
        )
        
        return {
            "account_details": account_info,
            "campaigns": campaigns,
            "ad_groups": ad_groups,
            "ads": ads,
            "campaign_metrics": campaign_metrics,
            "ad_group_metrics": ad_group_metrics,
            "ad_metrics": ad_metrics,
        }
