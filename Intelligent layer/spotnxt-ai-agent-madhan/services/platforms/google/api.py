# services/platforms/google/api.py
"""
Google Ads API Client (Scenario C)

Communicates with Google Ads servers using the REST API (v24).
Handles fetching campaigns, ad groups, ads, performance metrics, 
Quality Score, Impression Share, and Search Terms reports.

Why REST instead of gRPC SDK?
  - Consistency with Meta's HTTP-based approach
  - Simpler deployment (no protobuf compilation)
  - Easier debugging (plain JSON)
  
Google Ads REST API Docs:
  https://developers.google.com/google-ads/api/rest/reference/rest/v24
"""

import logging
import requests
from typing import Any, Dict, List, Optional
from config import settings

log = logging.getLogger("google_ads_api")

# Google Ads API base URL
GOOGLE_ADS_API_BASE = "https://googleads.googleapis.com/v24"


class GoogleAdsApiClient:
    """
    Low-level Google Ads REST API client.
    
    Handles authentication headers, GAQL queries, and rate limiting.
    All methods return raw dicts — normalization happens in the adapter.
    """
    
    def __init__(self, developer_token: str = None, login_customer_id: str = None):
        self.developer_token = developer_token or settings.GOOGLE_DEVELOPER_TOKEN
        self.login_customer_id = login_customer_id or getattr(settings, "GOOGLE_LOGIN_CUSTOMER_ID", "")
    
    def _get_headers(self, access_token: str) -> Dict[str, str]:
        """Build the required headers for Google Ads API requests."""
        headers = {
            "Authorization": f"Bearer {access_token}",
            "developer-token": self.developer_token,
            "Content-Type": "application/json",
        }
        # login-customer-id is required when accessing accounts via a Manager (MCC)
        if self.login_customer_id:
            clean_id = str(self.login_customer_id).replace("-", "").replace('"', '').replace("'", "")
            headers["login-customer-id"] = clean_id
            
        log.info(f"[GOOGLE ADS DEBUG] Request Headers (excluding auth): login-customer-id={headers.get('login-customer-id')}, developer-token={headers.get('developer-token')}")
        return headers
    
    def _clean_customer_id(self, customer_id: str) -> str:
        """Remove dashes and quotes from customer ID (e.g., "123-456-7890" → 1234567890)."""
        return str(customer_id).replace("-", "").replace('"', '').replace("'", "")
    
    # -------------------------------------------------------------------------
    # GAQL SEARCH — The core query method
    # -------------------------------------------------------------------------
    
    def search(
        self, 
        customer_id: str, 
        access_token: str, 
        query: str,
        page_size: int = 1000,
    ) -> List[Dict[str, Any]]:
        """
        Execute a Google Ads Query Language (GAQL) search.
        
        GAQL is similar to SQL:
            SELECT campaign.id, campaign.name FROM campaign WHERE campaign.status = 'ENABLED'
            
        Returns a flat list of result dicts.
        """
        clean_id = self._clean_customer_id(customer_id)
        url = f"{GOOGLE_ADS_API_BASE}/customers/{clean_id}/googleAds:searchStream"
        
        payload = {"query": query}
        headers = self._get_headers(access_token)
        
        try:
            response = requests.post(url, json=payload, headers=headers, timeout=60)
            
            if response.status_code != 200:
                log.error(f"[GOOGLE ADS] Search failed ({response.status_code}): {response.text[:500]}")
                response.raise_for_status()
            
            data = response.json()
            
            # searchStream returns an array of batches
            results = []
            if isinstance(data, list):
                for batch in data:
                    for row in batch.get("results", []):
                        results.append(self._flatten_row(row))
            elif isinstance(data, dict):
                for row in data.get("results", []):
                    results.append(self._flatten_row(row))
            
            log.info(f"[GOOGLE ADS] Query returned {len(results)} results")
            return results
            
        except requests.exceptions.RequestException as e:
            log.error(f"[GOOGLE ADS] Request failed: {e}")
            raise
    
    def _flatten_row(self, row: Dict[str, Any]) -> Dict[str, Any]:
        """
        Flatten a nested Google Ads API response row into a simple dict.
        
        Input:  {"campaign": {"id": "123", "name": "My Campaign"}, "metrics": {"clicks": 42}}
        Output: {"campaign_id": "123", "name": "My Campaign", "clicks": 42}
        """
        flat = {}
        for resource_key, resource_data in row.items():
            if isinstance(resource_data, dict):
                for field_key, field_value in resource_data.items():
                    # Use short key (e.g., "id", "name") — prefix with resource if ambiguous
                    if field_key in ("id",):
                        flat[f"{resource_key}_{field_key}"] = field_value
                    elif field_key == "resourceName":
                        flat[f"{resource_key}_resource_name"] = field_value
                    else:
                        flat[field_key] = field_value
            else:
                flat[resource_key] = resource_data
        return flat
    
    # -------------------------------------------------------------------------
    # CAMPAIGNS
    # -------------------------------------------------------------------------
    
    def fetch_campaigns(
        self, 
        customer_id: str, 
        access_token: str,
        status_filter: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Fetch all campaigns for a customer.
        
        Returns list of dicts with campaign details + budget info.
        """
        query = """
            SELECT 
                campaign.id, 
                campaign.name, 
                campaign.status, 
                campaign.advertising_channel_type,
                campaign.advertising_channel_sub_type,
                campaign.bidding_strategy_type,
                campaign_budget.amount_micros,
                campaign.start_date,
                campaign.end_date
            FROM campaign
        """
        
        if status_filter:
            query += f" WHERE campaign.status = '{status_filter}'"
        
        query += " ORDER BY campaign.name"
        
        results = self.search(customer_id, access_token, query)
        
        # Remap to cleaner field names
        campaigns = []
        for row in results:
            campaigns.append({
                "campaign_id": row.get("campaign_id", ""),
                "name": row.get("name", ""),
                "status": row.get("status", ""),
                "campaign_type": row.get("advertising_channel_type", ""),
                "advertising_channel_sub_type": row.get("advertising_channel_sub_type", ""),
                "bidding_strategy": row.get("bidding_strategy_type", ""),
                "budget_amount_micros": int(row.get("amount_micros", 0)),
                "daily_budget": int(row.get("amount_micros", 0)) / 1_000_000,
                "start_date": row.get("start_date"),
                "end_date": row.get("end_date"),
            })
        
        log.info(f"[GOOGLE ADS] Fetched {len(campaigns)} campaigns for {customer_id}")
        return campaigns
    
    # -------------------------------------------------------------------------
    # AD GROUPS
    # -------------------------------------------------------------------------
    
    def fetch_ad_groups(
        self, 
        customer_id: str, 
        access_token: str,
        campaign_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Fetch ad groups, optionally filtered by campaign."""
        query = """
            SELECT 
                ad_group.id,
                ad_group.name,
                ad_group.status,
                ad_group.type,
                ad_group.cpc_bid_micros,
                campaign.id
            FROM ad_group
        """
        
        if campaign_id:
            query += f" WHERE campaign.id = {campaign_id}"
        
        results = self.search(customer_id, access_token, query)
        
        ad_groups = []
        for row in results:
            ad_groups.append({
                "ad_group_id": row.get("ad_group_id", ""),
                "name": row.get("name", ""),
                "status": row.get("status", ""),
                "type": row.get("type", ""),
                "cpc_bid_micros": int(row.get("cpc_bid_micros", 0)),
                "campaign_id": row.get("campaign_id", ""),
            })
        
        log.info(f"[GOOGLE ADS] Fetched {len(ad_groups)} ad groups")
        return ad_groups
    
    # -------------------------------------------------------------------------
    # ADS
    # -------------------------------------------------------------------------
    
    def fetch_ads(
        self, 
        customer_id: str, 
        access_token: str,
        campaign_id: Optional[str] = None,
        ad_group_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Fetch ads with their creative details."""
        query = """
            SELECT 
                ad_group_ad.ad.id,
                ad_group_ad.ad.name,
                ad_group_ad.status,
                ad_group_ad.ad.type,
                ad_group_ad.ad.responsive_search_ad.headlines,
                ad_group_ad.ad.responsive_search_ad.descriptions,
                ad_group_ad.ad.final_urls,
                ad_group.id,
                campaign.id
            FROM ad_group_ad
        """
        
        conditions = []
        if campaign_id:
            conditions.append(f"campaign.id = {campaign_id}")
        if ad_group_id:
            conditions.append(f"ad_group.id = {ad_group_id}")
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        
        results = self.search(customer_id, access_token, query)
        
        ads = []
        for row in results:
            # Extract responsive search ad components
            headlines = row.get("headlines", [])
            descriptions = row.get("descriptions", [])
            final_urls = row.get("final_urls", [])
            
            ads.append({
                "ad_id": row.get("ad_group_ad_id", row.get("ad_id", "")),
                "name": row.get("name", ""),
                "status": row.get("status", ""),
                "ad_type": row.get("type", "RESPONSIVE_SEARCH_AD"),
                "headlines": headlines,
                "descriptions": descriptions,
                "final_urls": final_urls,
                "ad_group_id": row.get("ad_group_id", ""),
                "campaign_id": row.get("campaign_id", ""),
            })
        
        log.info(f"[GOOGLE ADS] Fetched {len(ads)} ads")
        return ads
    
    # -------------------------------------------------------------------------
    # PERFORMANCE METRICS
    # -------------------------------------------------------------------------
    
    def fetch_campaign_metrics(
        self, 
        customer_id: str, 
        access_token: str,
        date_range: Optional[Dict[str, str]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Fetch campaign-level performance metrics.
        
        Args:
            date_range: {"since": "YYYY-MM-DD", "until": "YYYY-MM-DD"}
                        If not provided, defaults to last 30 days.
        """
        query = """
            SELECT 
                campaign.id,
                campaign.name,
                segments.date,
                metrics.cost_micros,
                metrics.impressions,
                metrics.clicks,
                metrics.conversions,
                metrics.conversions_value,
                metrics.ctr,
                metrics.average_cpc,
                metrics.average_cpm,
                metrics.search_impression_share
            FROM campaign
        """
        
        if date_range:
            since = date_range.get("since", "")
            until = date_range.get("until", "")
            if since and until:
                query += f" WHERE segments.date BETWEEN '{since}' AND '{until}'"
        else:
            query += " WHERE segments.date DURING LAST_30_DAYS"
        
        query += " ORDER BY segments.date DESC"
        
        results = self.search(customer_id, access_token, query)
        
        metrics = []
        for row in results:
            metrics.append({
                "campaign_id": row.get("campaign_id", ""),
                "name": row.get("name", ""),
                "date": row.get("date", ""),
                "cost_micros": int(row.get("cost_micros", 0)),
                "impressions": int(row.get("impressions", 0)),
                "clicks": int(row.get("clicks", 0)),
                "conversions": float(row.get("conversions", 0)),
                "conversions_value": float(row.get("conversions_value", 0)),
                "ctr": float(row.get("ctr", 0)),
                "average_cpc": int(row.get("average_cpc", 0)),
                "average_cpm": float(row.get("average_cpm", 0)),
                "search_impression_share": row.get("search_impression_share"),
            })
        
        log.info(f"[GOOGLE ADS] Fetched {len(metrics)} metric rows")
        return metrics
    
    # -------------------------------------------------------------------------
    # QUALITY SCORE (Keyword Level)
    # -------------------------------------------------------------------------
    
    def fetch_quality_scores(
        self, 
        customer_id: str, 
        access_token: str,
        campaign_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Fetch keyword-level Quality Score data.
        Includes the three QS components: expected CTR, ad relevance, landing page.
        """
        query = """
            SELECT 
                keyword_view.resource_name,
                ad_group_criterion.keyword.text,
                ad_group_criterion.keyword.match_type,
                ad_group_criterion.quality_info.quality_score,
                ad_group_criterion.quality_info.creative_quality_score,
                ad_group_criterion.quality_info.search_predicted_ctr,
                ad_group_criterion.quality_info.post_click_quality_score,
                ad_group.id,
                campaign.id,
                metrics.impressions,
                metrics.clicks,
                metrics.cost_micros
            FROM keyword_view
        """
        
        if campaign_id:
            query += f" WHERE campaign.id = {campaign_id}"
        
        results = self.search(customer_id, access_token, query)
        
        quality_data = []
        for row in results:
            quality_data.append({
                "keyword_text": row.get("text", ""),
                "match_type": row.get("match_type", ""),
                "quality_score": row.get("quality_score"),
                "creative_quality_score": row.get("creative_quality_score", ""),
                "search_predicted_ctr": row.get("search_predicted_ctr", ""),
                "post_click_quality_score": row.get("post_click_quality_score", ""),
                "ad_group_id": row.get("ad_group_id", ""),
                "campaign_id": row.get("campaign_id", ""),
                "impressions": int(row.get("impressions", 0)),
                "clicks": int(row.get("clicks", 0)),
                "cost_micros": int(row.get("cost_micros", 0)),
            })
        
        return quality_data
    
    # -------------------------------------------------------------------------
    # SEARCH TERMS REPORT
    # -------------------------------------------------------------------------
    
    def fetch_search_terms(
        self, 
        customer_id: str, 
        access_token: str,
        campaign_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Fetch Search Terms report — actual queries users typed that triggered ads.
        Only available for Search campaigns.
        """
        query = """
            SELECT 
                search_term_view.search_term,
                search_term_view.status,
                campaign.id,
                ad_group.id,
                metrics.impressions,
                metrics.clicks,
                metrics.cost_micros,
                metrics.conversions,
                metrics.ctr
            FROM search_term_view
            WHERE segments.date DURING LAST_30_DAYS
        """
        
        if campaign_id:
            query += f" AND campaign.id = {campaign_id}"
        
        results = self.search(customer_id, access_token, query)
        
        search_terms = []
        for row in results:
            search_terms.append({
                "search_term": row.get("search_term", ""),
                "status": row.get("status", ""),
                "campaign_id": row.get("campaign_id", ""),
                "ad_group_id": row.get("ad_group_id", ""),
                "impressions": int(row.get("impressions", 0)),
                "clicks": int(row.get("clicks", 0)),
                "cost_micros": int(row.get("cost_micros", 0)),
                "conversions": float(row.get("conversions", 0)),
                "ctr": float(row.get("ctr", 0)),
            })
        
        return search_terms
    
    # -------------------------------------------------------------------------
    # ACCESSIBLE CUSTOMERS
    # -------------------------------------------------------------------------
    
    def list_accessible_customers(self, access_token: str) -> List[str]:
        """List all customer IDs accessible with the current credentials."""
        url = f"{GOOGLE_ADS_API_BASE}/customers:listAccessibleCustomers"
        headers = self._get_headers(access_token)
        
        response = requests.get(url, headers=headers, timeout=30)
        
        if response.status_code != 200:
            log.error(f"[GOOGLE ADS] listAccessibleCustomers failed: {response.text[:500]}")
            return []
        
        data = response.json()
        resource_names = data.get("resourceNames", [])
        
        # Extract customer IDs from resource names (e.g., "customers/1234567890")
        customer_ids = [name.split("/")[-1] for name in resource_names]
        return customer_ids

    # -------------------------------------------------------------------------
    # MUTATION (CREATE / UPDATE / DELETE)
    # -------------------------------------------------------------------------
    
    def mutate(
        self,
        customer_id: str,
        access_token: str,
        service_name: str,
        operations: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """
        Execute a mutate request for a specific Google Ads service.
        service_name examples: 'campaigns', 'adGroups', 'adGroupAds'
        """
        clean_id = self._clean_customer_id(customer_id)
        url = f"{GOOGLE_ADS_API_BASE}/customers/{clean_id}/{service_name}:mutate"
        
        payload = {"operations": operations}
        headers = self._get_headers(access_token)
        
        try:
            response = requests.post(url, json=payload, headers=headers, timeout=60)
            
            if response.status_code != 200:
                log.error(f"[GOOGLE ADS] Mutate {service_name} failed ({response.status_code}): {response.text[:500]}")
                response.raise_for_status()
                
            return response.json()
        except Exception as e:
            log.error(f"[GOOGLE ADS] Exception in mutate {service_name}: {str(e)}")
            raise
