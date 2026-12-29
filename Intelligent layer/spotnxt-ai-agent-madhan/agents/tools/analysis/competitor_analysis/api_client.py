# agents/tools/analysis/competitor_analysis/api_client.py
import requests
import os
import re
import json
import logging
from datetime import datetime
from typing import List, Dict, Any

from config import settings

logger = logging.getLogger(__name__)

class MetaAdsLibraryClient:
    def __init__(self):
        self.access_token = os.getenv("META_ACCESS_TOKEN")
        # Use v19.0. It is stable for Page ID lookups if we don't over-filter.
        self.base_url = "https://graph.facebook.com/v19.0/ads_archive"
        
        if not self.access_token:
            logger.warning("⚠️ META_ACCESS_TOKEN is missing. Competitor fetch will fail.")

    def fetch_winning_ads(self, search_term_or_id: str, is_page_id: bool = False, limit: int = 15) -> List[Dict[str, Any]]:
        """
        Fetches 'ACTIVE' ads using an expanded query, extracting all available details.
        """
        if not self.access_token:
            return []

        # Expanded fields to fetch maximum detail for commercial ads
        fields = "id,ad_creation_time,ad_creative_bodies,ad_creative_link_captions,ad_creative_link_descriptions,ad_creative_link_titles,ad_snapshot_url,bylines,currency,languages,page_id,page_name,page_profile_picture_url,publisher_platforms"

        params = {
            "access_token": self.access_token,
            "ad_active_status": "ACTIVE",
            "ad_type": "ALL",
            "fields": fields,
            "limit": limit
        }

        if is_page_id:
            params["search_page_ids"] = search_term_or_id
        else:
            params["search_terms"] = search_term_or_id
            params["ad_reached_countries"] = json.dumps(['US', 'IN', 'GB', 'CA', 'AU']) 

        try:
            logger.info(f"📡 Fetching Meta API for '{search_term_or_id}'...")
            response = requests.get(self.base_url, params=params, timeout=30)
            
            if response.status_code != 200:
                logger.error(f"Meta API Error ({response.status_code}) for ID {search_term_or_id}: {response.text}")
                return []
            
            data = response.json().get("data", [])
            # Enrich and filter
            enriched_ads = self._extract_snapshot_media(data)
            return self._filter_by_longevity(enriched_ads)

        except requests.exceptions.RequestException as e:
            logger.error(f"Request Failed for '{search_term_or_id}': {e}")
            return []

    def _extract_snapshot_media(self, ads: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Passes the ad snapshot URLs back to Meta to scrape the raw HTML and extract the native image/video URLs.
        """
        for ad in ads:
            snapshot_url = ad.get("ad_snapshot_url")
            ad["images"] = []
            ad["videos"] = []
            if not snapshot_url:
                continue
                
            try:
                # Add access token to view the ad iframe natively
                res = requests.get(snapshot_url + f"&access_token={self.access_token}", timeout=10)
                html = res.text
                
                # Regex out the media URLs embedded in the javascript payload
                images = re.findall(r'"resized_image_url":"(.*?)"', html)
                if not images:
                    images = re.findall(r'"image_url":"(.*?)"', html)
                
                videos = re.findall(r'"video_hd_url":"(.*?)"', html)
                if not videos:
                    videos = re.findall(r'"video_url":"(.*?)"', html)
                    
                ad["images"] = [img.replace("\\/", "/") for img in set(images) if img]
                ad["videos"] = [vid.replace("\\/", "/") for vid in set(videos) if vid]
            except Exception as e:
                logger.warning(f"Failed to extract media from snapshot {ad.get('id')}: {e}")
                
        return ads

    def _filter_by_longevity(self, ads: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        winning_ads = []
        today = datetime.now()
        min_days = settings.MIN_DAYS_ACTIVE or 4
        
        for ad in ads:
            start_time_str = ad.get("ad_creation_time")
            if not start_time_str:
                continue
            try:
                start_date = datetime.strptime(start_time_str, "%Y-%m-%d")
                days_active = (today - start_date).days
                ad['days_active'] = days_active 
                if days_active >= min_days:
                    winning_ads.append(ad)
            except ValueError:
                continue
                
        return sorted(winning_ads, key=lambda x: x['days_active'], reverse=True)

    def fetch_competitor_ads(self, search_terms: str, limit: int = 10):
        return self.fetch_winning_ads(search_terms, is_page_id=False, limit=limit)