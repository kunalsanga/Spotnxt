import logging
from typing import List
from app.schemas.ad import Ad

logger = logging.getLogger("scraper.validator")

class AdValidator:
    def validate(self, ads: List[Ad]) -> List[Ad]:
        """Filters out ads that do not meet the criteria."""
        valid_ads = []
        for ad in ads:
            if not ad.brand or not ad.meta_ad_id:
                logger.warning("Dropping invalid ad: missing brand or meta_ad_id")
                continue
            
            # Additional validation logic can go here (e.g., checking if it's too old)
            valid_ads.append(ad)
            
        return valid_ads
