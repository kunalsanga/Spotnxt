# services/meta/audience_builder.py
"""
Audience Builder Service

Creates and manages Meta Custom Audiences for the Warm + Hot funnel stages.

Audience types:
  WARM:
    - Website Visitors    (PageView event, 30-day window)
    - Engagement Audience (Instagram/Facebook interactions)
  HOT:
    - Add to Cart         (AddToCart event, exclude Purchase buyers)
    - Checkout Initiators (InitiateCheckout event, exclude Purchase buyers)

Usage:
    builder = AudienceBuilder(meta_service)
    result  = await builder.build_funnel_audiences(
        ad_account_id="act_123",
        access_token="...",
        pixel_id="...",
        page_id="...",
    )
    # result = {
    #   "website_visitors":  {"id": "...", "name": "...", "available": True},
    #   "engagement":        {"id": "...", "name": "...", "available": True},
    #   "add_to_cart":       {"id": "...", "name": "...", "available": True},
    #   "pixel_events":      ["PageView", "AddToCart", ...],
    # }
"""

import logging
from typing import Any, Dict, List, Optional

from services.meta.meta_api import MetaAdsService

log = logging.getLogger("audience_builder")


# ---------------------------------------------------------------------------
# Audience name templates (deterministic so we can re-use existing ones)
# ---------------------------------------------------------------------------
_AUDIENCE_NAMES = {
    "website_visitors":   "SpotNxt - Website Visitors (30d)",
    "add_to_cart":        "SpotNxt - Add to Cart (14d)",
    "checkout":           "SpotNxt - Checkout Initiators (14d)",
    "engagement_ig":      "SpotNxt - Instagram Engagers (90d)",
    "engagement_fb":      "SpotNxt - Facebook Engagers (90d)",
}


class AudienceBuilder:
    """
    Builds and caches Meta Custom Audiences for a given ad account.

    Checks for existing audiences by name before creating new ones
    to avoid duplicates.
    """

    def __init__(self, meta: MetaAdsService):
        self.meta = meta

    # -----------------------------------------------------------------------
    # Public API
    # -----------------------------------------------------------------------

    async def build_funnel_audiences(
        self,
        ad_account_id: str,
        access_token:  str,
        pixel_id:      str = "",
        page_id:       str = "",
    ) -> Dict[str, Any]:
        """
        Create (or re-use existing) custom audiences for all warm + hot stages.

        Returns a dict describing each audience with keys:
            id, name, available (bool)
        plus pixel_events list.
        """
        result: Dict[str, Any] = {
            "website_visitors": {"available": False},
            "engagement":       {"available": False},
            "add_to_cart":      {"available": False},
            "checkout":         {"available": False},
            "pixel_events":     [],
        }

        # 1.  Fetch what pixel events have fired (tells us which HOT audiences are possible)
        pixel_events: List[str] = []
        if pixel_id:
            try:
                pixel_events = await self.meta.get_pixel_events(pixel_id, access_token)
                result["pixel_events"] = pixel_events
                log.info(f"[AUDIENCE] Pixel {pixel_id} has events: {pixel_events}")
            except Exception as e:
                log.warning(f"[AUDIENCE] Could not fetch pixel events: {e}")

        # 2.  Load existing audiences once (avoid duplicates)
        existing: Dict[str, str] = {}  # name → id
        try:
            existing = await self.meta.get_custom_audience_map(ad_account_id, access_token)
        except Exception as e:
            log.warning(f"[AUDIENCE] Could not fetch existing audiences: {e}")

        # 3.  WARM — Website Visitors (requires pixel with PageView)
        has_pageview = "PageView" in pixel_events or not pixel_events  # assume if not sure
        if pixel_id and has_pageview:
            aud = await self._get_or_create_website_visitors(
                ad_account_id, access_token, pixel_id, existing
            )
            result["website_visitors"] = aud

        # 4.  WARM — Engagement (requires page_id or Instagram account)
        if page_id:
            aud = await self._get_or_create_engagement(
                ad_account_id, access_token, page_id, existing
            )
            result["engagement"] = aud

        # 5.  HOT — Add to Cart (requires AddToCart pixel event)
        if pixel_id and "AddToCart" in pixel_events:
            aud = await self._get_or_create_add_to_cart(
                ad_account_id, access_token, pixel_id, existing
            )
            result["add_to_cart"] = aud

        # 6.  HOT — Checkout (requires InitiateCheckout pixel event)
        if pixel_id and "InitiateCheckout" in pixel_events:
            aud = await self._get_or_create_checkout(
                ad_account_id, access_token, pixel_id, existing
            )
            result["checkout"] = aud

        available = [k for k, v in result.items() if isinstance(v, dict) and v.get("available")]
        log.info(f"[AUDIENCE] Funnel audiences ready: {available}")
        return result

    # -----------------------------------------------------------------------
    # Private: individual audience creators
    # -----------------------------------------------------------------------

    async def _get_or_create_website_visitors(
        self,
        ad_account_id: str,
        access_token:  str,
        pixel_id:      str,
        existing:      Dict[str, str],
    ) -> Dict[str, Any]:
        name = _AUDIENCE_NAMES["website_visitors"]
        if name in existing:
            log.info(f"[AUDIENCE] Re-using existing: {name} ({existing[name]})")
            return {"id": existing[name], "name": name, "available": True, "reused": True}

        try:
            resp = await self.meta.create_custom_audience(
                ad_account_id,
                access_token,
                {
                    "name":           name,
                    "description":    "People who visited the website in the last 30 days",
                    "subtype":        "WEBSITE",
                    "retention_days": 30,
                    "rule": {
                        "inclusions": {
                            "operator": "or",
                            "rules": [{
                                "event_sources": [{"id": pixel_id, "type": "pixel"}],
                                "retention_seconds": 2592000,   # 30 days
                                "filter": {
                                    "operator": "and",
                                    "filters": [{"field": "event", "operator": "=", "value": "PageView"}],
                                },
                            }],
                        }
                    },
                },
            )
            return {"id": resp["id"], "name": name, "available": True, "reused": False}
        except Exception as e:
            log.error(f"[AUDIENCE] Failed to create website visitors audience: {e}")
            return {"available": False, "error": str(e)}

    async def _get_or_create_engagement(
        self,
        ad_account_id: str,
        access_token:  str,
        page_id:       str,
        existing:      Dict[str, str],
    ) -> Dict[str, Any]:
        name = _AUDIENCE_NAMES["engagement_fb"]
        if name in existing:
            log.info(f"[AUDIENCE] Re-using existing: {name} ({existing[name]})")
            return {"id": existing[name], "name": name, "available": True, "reused": True}

        try:
            resp = await self.meta.create_custom_audience(
                ad_account_id,
                access_token,
                {
                    "name":           name,
                    "description":    "People who engaged with the Facebook page in last 90 days",
                    "subtype":        "ENGAGEMENT",
                    "retention_days": 90,
                    "rule": {
                        "inclusions": {
                            "operator": "or",
                            "rules": [{
                                "event_sources": [{"id": page_id, "type": "page"}],
                                "retention_seconds": 7776000,   # 90 days
                                "filter": {
                                    "operator": "and",
                                    "filters": [
                                        {
                                            "field":    "event",
                                            "operator": "eq",
                                            "value":    "page_engaged",
                                        }
                                    ],
                                },
                            }],
                        }
                    },
                },
            )
            return {"id": resp["id"], "name": name, "available": True, "reused": False}
        except Exception as e:
            log.error(f"[AUDIENCE] Failed to create engagement audience: {e}")
            return {"available": False, "error": str(e)}

    async def _get_or_create_add_to_cart(
        self,
        ad_account_id: str,
        access_token:  str,
        pixel_id:      str,
        existing:      Dict[str, str],
    ) -> Dict[str, Any]:
        name = _AUDIENCE_NAMES["add_to_cart"]
        if name in existing:
            log.info(f"[AUDIENCE] Re-using existing: {name} ({existing[name]})")
            return {"id": existing[name], "name": name, "available": True, "reused": True}

        try:
            resp = await self.meta.create_custom_audience(
                ad_account_id,
                access_token,
                {
                    "name":           name,
                    "description":    "People who added to cart but did NOT purchase (last 14 days)",
                    "subtype":        "WEBSITE",
                    "retention_days": 14,
                    "rule": {
                        "inclusions": {
                            "operator": "or",
                            "rules": [{
                                "event_sources": [{"id": pixel_id, "type": "pixel"}],
                                "retention_seconds": 1209600,   # 14 days
                                "filter": {
                                    "operator": "and",
                                    "filters": [{"field": "event", "operator": "=", "value": "AddToCart"}],
                                },
                            }],
                        },
                        "exclusions": {
                            "operator": "or",
                            "rules": [{
                                "event_sources": [{"id": pixel_id, "type": "pixel"}],
                                "retention_seconds": 1209600,
                                "filter": {
                                    "operator": "and",
                                    "filters": [{"field": "event", "operator": "=", "value": "Purchase"}],
                                },
                            }],
                        },
                    },
                },
            )
            return {"id": resp["id"], "name": name, "available": True, "reused": False}
        except Exception as e:
            log.error(f"[AUDIENCE] Failed to create add-to-cart audience: {e}")
            return {"available": False, "error": str(e)}

    async def _get_or_create_checkout(
        self,
        ad_account_id: str,
        access_token:  str,
        pixel_id:      str,
        existing:      Dict[str, str],
    ) -> Dict[str, Any]:
        name = _AUDIENCE_NAMES["checkout"]
        if name in existing:
            log.info(f"[AUDIENCE] Re-using existing: {name} ({existing[name]})")
            return {"id": existing[name], "name": name, "available": True, "reused": True}

        try:
            resp = await self.meta.create_custom_audience(
                ad_account_id,
                access_token,
                {
                    "name":           name,
                    "description":    "People who initiated checkout but did NOT purchase (last 14 days)",
                    "subtype":        "WEBSITE",
                    "retention_days": 14,
                    "rule": {
                        "inclusions": {
                            "operator": "or",
                            "rules": [{
                                "event_sources": [{"id": pixel_id, "type": "pixel"}],
                                "retention_seconds": 1209600,
                                "filter": {
                                    "operator": "and",
                                    "filters": [{"field": "event", "operator": "=", "value": "InitiateCheckout"}],
                                },
                            }],
                        },
                        "exclusions": {
                            "operator": "or",
                            "rules": [{
                                "event_sources": [{"id": pixel_id, "type": "pixel"}],
                                "retention_seconds": 1209600,
                                "filter": {
                                    "operator": "and",
                                    "filters": [{"field": "event", "operator": "=", "value": "Purchase"}],
                                },
                            }],
                        },
                    },
                },
            )
            return {"id": resp["id"], "name": name, "available": True, "reused": False}
        except Exception as e:
            log.error(f"[AUDIENCE] Failed to create checkout audience: {e}")
            return {"available": False, "error": str(e)}
