"""Official Meta Graph API source (``ads_archive``).

IMPORTANT LIMITATION (from the official docs, Graph API v26.0): the
official Ad Library API only returns *commercial* ads that reached a
location in the EU, plus political/issue ads globally. It therefore
cannot be the primary source for a global commercial-brand product.
It is implemented here as an isolated adapter for:

- EU-reached commercial ads (spend/impressions available).
- Political/issue ads globally (spend/impressions/demographics).

Requires a Meta access token (META_ACCESS_TOKEN) and does NOT use the
undocumented internal endpoint at all.
"""
from __future__ import annotations

import logging
from collections.abc import AsyncIterator

from app.core.config import Settings, get_settings
from app.core.retry import RequestMetrics, retry_async
from app.normalization import normalize_graph_ad
from app.sources.base import (
    AdBatch,
    BrandReference,
    HttpResponse,
    HttpTransport,
    MetaAdsSource,
    SourceError,
    build_transport,
)

logger = logging.getLogger(__name__)

GRAPH_API_URL = "https://graph.facebook.com/v26.0/ads_archive"

# Requested fields (subset available for commercial ads).
FIELDS = (
    "id,page_id,page_name,ad_creative_bodies,ad_creative_link_titles,"
    "ad_creative_link_descriptions,ad_creative_link_captions,"
    "ad_snapshot_url,ad_delivery_start_time,ad_delivery_stop_time,"
    "publisher_platforms,languages,media_type,currency,"
    "spend,impressions,is_active,ad_active_status,"
    "call_to_action_types,reached_countries,estimated_audience_size"
)


class MetaGraphSource(MetaAdsSource):
    """Official Graph API adapter."""

    name = "meta_graph"

    def __init__(
        self,
        settings: Settings | None = None,
        transport: HttpTransport | None = None,
        metrics: RequestMetrics | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._token = self._settings.meta_access_token
        self._transport = transport or build_transport(
            "httpx", timeout=self._settings.request_timeout
        )
        self.metrics_obj = metrics or RequestMetrics()

    def metrics(self) -> RequestMetrics:
        return self.metrics_obj

    async def resolve_brand(
        self, name: str, country: str, page_id: str | None = None
    ) -> BrandReference:
        """The official API has no page-search endpoint: a page_id is required."""
        if not page_id:
            raise SourceError(
                "Official Graph API cannot resolve brands by name - provide page_id"
            )
        return BrandReference(page_id=str(page_id), page_name=name, source=self.name)

    async def iter_brand_ads(
        self,
        brand: BrandReference,
        country: str,
        max_ads: int | None = None,
        max_pages: int | None = None,
    ) -> AsyncIterator[AdBatch]:
        if not self._token:
            raise SourceError("META_ACCESS_TOKEN is required for the official Graph API")
        params = {
            "access_token": self._token,
            "ad_reached_countries": f'["{country}"]',
            "search_page_ids": f'[{brand.page_id}]',
            "ad_active_status": "ACTIVE",
            "ad_type": "ALL",
            "fields": FIELDS,
            "limit": 100,
        }
        after: str | None = None
        page_number = 0
        ads_seen = 0

        while True:
            if max_pages is not None and page_number >= max_pages:
                return
            if max_ads is not None and ads_seen >= max_ads:
                return
            page_number += 1
            current = dict(params)
            if after:
                current["after"] = after
            current["limit"] = min(100, max_ads - ads_seen) if max_ads else 100

            response = await self._request_graph(current)
            data = response.json()
            items = data.get("data") or []
            batch: list = []
            for raw in items:
                try:
                    batch.append(normalize_graph_ad(raw, country=country))
                    ads_seen += 1
                except (ValueError, TypeError):
                    continue

            paging = data.get("paging") or {}
            cursors = paging.get("cursors") or {}
            has_next = bool(cursors.get("after"))
            end_cursor = cursors.get("after")
            logger.debug("graph page %d: %d ads, has_next=%s", page_number, len(batch), has_next)
            yield AdBatch(
                ads=batch,
                page_number=page_number,
                has_next_page=has_next,
                end_cursor=end_cursor,
                raw=data,
            )
            if not has_next:
                return
            after = end_cursor

    async def _request_graph(self, params: dict) -> HttpResponse:
        metrics = self.metrics_obj
        import time

        async def call():
            return await self._transport.request(
                "GET", GRAPH_API_URL, params=params, timeout=self._settings.request_timeout
            )

        start = time.perf_counter()
        try:
            response = await retry_async(
                call,
                max_retries=self._settings.max_retries,
                base_delay=self._settings.retry_base_delay,
                max_delay=self._settings.retry_max_delay,
                metrics=metrics,
            )
        finally:
            metrics.requests += 1
            metrics.record_latency(time.perf_counter() - start)
        if response.status_code != 200:
            raise SourceError(f"Graph API request failed with HTTP {response.status_code}")
        return response

    async def close(self) -> None:
        await self._transport.close()