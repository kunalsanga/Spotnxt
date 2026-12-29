"""Fixture source: deterministic synthetic Meta responses.

Used by:
- ``scripts/benchmark.py --fixture`` (full pipeline, no network).
- Tests that need a realistic multi-page response stream.

Synthetic ads mimic the internal endpoint's "live flat" format exactly
(body dict, videos[], images[], page_id, ...) so the normalizer is
exercised for real.
"""
from __future__ import annotations

import logging
from collections.abc import AsyncIterator

from app.core.retry import RequestMetrics
from app.sources.base import AdBatch, BrandReference, MetaAdsSource, PageHit, SourceError

logger = logging.getLogger(__name__)


class FixtureSource(MetaAdsSource):
    """Deterministic source serving realistic fixture responses.

    Each brand gets ``pages_per_brand`` pages of ``ads_per_page`` ads.
    A configurable fraction of ad IDs is duplicated across brands to
    exercise the idempotent upsert path in benchmarks.
    """

    name = "fixture"

    def __init__(
        self,
        ads_per_page: int = 8,
        pages_per_brand: int = 2,
        duplicate_fraction: float = 0.05,
        fail_brands: set[str] | None = None,
    ) -> None:
        self.ads_per_page = ads_per_page
        self.pages_per_brand = pages_per_brand
        self.duplicate_fraction = duplicate_fraction
        self.fail_brands = fail_brands or set()
        self.metrics_obj = RequestMetrics()
        self._brand_index: dict[str, BrandReference] = {}

    def metrics(self) -> RequestMetrics:
        return self.metrics_obj

    async def resolve_brand(
        self, name: str, country: str, page_id: str | None = None
    ) -> BrandReference:
        if page_id:
            ref = BrandReference(page_id=str(page_id), page_name=name, source=self.name)
        else:
            pid = str(1000000000 + abs(hash(name)) % 900000000)
            ref = BrandReference(page_id=pid, page_name=name, source=self.name)
        self._brand_index[ref.page_id] = ref
        return ref

    async def iter_brand_ads(
        self,
        brand: BrandReference,
        country: str,
        max_ads: int | None = None,
        max_pages: int | None = None,
    ) -> AsyncIterator[AdBatch]:
        if brand.page_id in self.fail_brands:
            raise SourceError(f"FixtureSource configured to fail brand {brand.page_name!r}")

        from app.normalization import normalize_internal_ad

        total_pages = min(self.pages_per_brand, max_pages) if max_pages else self.pages_per_brand
        page_number = 0
        ads_seen = 0
        seed = int(brand.page_id) % (10 ** 9)

        for _ in range(total_pages):
            if max_ads is not None and ads_seen >= max_ads:
                return
            page_number += 1
            count = self.ads_per_page
            if max_ads is not None:
                count = min(count, max_ads - ads_seen)
            ads = []
            for i in range(count):
                ads_seen += 1
                ad_id = str(seed + ads_seen * 7919)
                raw = _fixture_ad(
                    ad_id=ad_id,
                    page_id=brand.page_id,
                    page_name=brand.page_name,
                    index=ads_seen,
                    duplicate=self.duplicate_fraction > 0 and ads_seen % int(1 / max(self.duplicate_fraction, 0.001)) == 0,
                    country=country,
                )
                try:
                    ads.append(normalize_internal_ad(raw, country=country))
                except (ValueError, TypeError):
                    continue
            has_next = page_number < total_pages
            yield AdBatch(
                ads=ads,
                page_number=page_number,
                has_next_page=has_next,
                end_cursor=f"cursor-{brand.page_id}-{page_number}" if has_next else None,
                raw={"fixture": True},
            )

    async def close(self) -> None:
        return None


def _fixture_ad(*, ad_id: str, page_id: str, page_name: str, index: int,
                duplicate: bool, country: str) -> dict:
    """Build a realistic 'live flat' ad dict."""
    base = 500000000 if duplicate else int(ad_id)
    return {
        "id": ad_id,
        "page_id": page_id,
        "page_name": page_name,
        "page_profile_uri": f"https://www.facebook.com/{page_id}",
        "page_like_count": 1000 + index % 50000,
        "is_active": True,
        "ad_status": "ACTIVE",
        "ad_delivery_start_time": f"2026-0{(index % 9) + 1}-0{(index % 8) + 1}T00:00:00+0000",
        "ad_delivery_stop_time": None,
        "body": {
            "text": (
                f"Fixture primary text for {page_name} ad #{index}. "
                "Limited time offer - save 20% today only!"
            )
        },
        "title": f"Exclusive Deal from {page_name}",
        "link_description": "Free shipping on orders over $50.",
        "link_url": "https://example.com/landing",
        "caption": "example.com",
        "cta_text": "Shop Now",
        "cta_type": "SHOP_NOW",
        "videos": [],
        "images": [
            {
                "original_image_url": (
                    f"https://scontent.example.net/v/t39.35426-6/{base}_n.jpg"
                ),
                "resized_image_url": (
                    f"https://scontent.example.net/v/t39.35426-6/{base}_rsz.jpg"
                ),
            }
        ],
        "publisher_platforms": ["facebook", "instagram"],
        "languages": ["en"],
        "currency": "USD",
        "spend": {"lower_bound": "1000", "upper_bound": "5000"},
        "impressions": {"lower_bound": "10000", "upper_bound": "50000"},
        "media_type": "IMAGE",
        "page_categories": [],
    }