"""Normalization unit tests: raw Meta shapes -> NormalizedAd."""
from __future__ import annotations

import pytest

from app.normalization import normalize_graph_ad, normalize_internal_ad
from tests.fixtures import cards_ad, internal_ad, legacy_ad


class TestInternalNormalization:
    def test_live_flat_format(self) -> None:
        ad = normalize_internal_ad(internal_ad("123456789"), country="US")
        assert ad.meta_ad_id == "123456789"
        assert ad.page_id == "100000000000001"
        assert ad.page_name == "Acme Corp"
        assert ad.status == "ACTIVE"
        assert ad.started_date is not None and ad.started_date.isoformat() == "2026-01-15"
        assert ad.primary_text.startswith("Primary text for ad 123456789")
        assert ad.headline == "Headline 123456789"
        assert ad.description == "Description for ad 123456789"
        assert ad.cta == "Shop Now"
        assert ad.landing_url == "https://shop.example.com/p/123456789"
        assert ad.landing_domain == "shop.example.com"
        assert ad.platforms == ["facebook", "instagram"]
        assert ad.languages == ["en"]
        assert ad.media_type == "IMAGE"
        assert ad.image_urls == ["https://scontent.example.net/v/t39.35426-6/123456789_n.jpg"]
        assert ad.spend_lower == 1000.0
        assert ad.spend_upper == 5000.0
        assert ad.impressions_lower == 10000
        assert ad.impressions_upper == 50000
        assert ad.currency == "USD"
        assert ad.raw_data is not None

    def test_video_ad(self) -> None:
        ad = normalize_internal_ad(internal_ad("42", include_video=True))
        assert ad.media_type == "VIDEO"
        assert ad.video_url == "https://video.example.net/42_hd.mp4"
        assert ad.image_urls == []

    def test_cards_format_uses_first_card_text(self) -> None:
        ad = normalize_internal_ad(cards_ad("777"))
        assert ad.primary_text == "Card one body for 777"
        assert ad.headline == "Card one title 777"
        assert ad.landing_domain == "one.example.com"
        # image urls from all cards are collected
        assert len(ad.image_urls) == 2

    def test_legacy_array_format(self) -> None:
        ad = normalize_internal_ad(legacy_ad("555"))
        assert ad.primary_text == "Legacy body 555"
        assert ad.headline == "Legacy title 555"
        assert ad.cta == "SHOP_NOW"
        assert ad.languages == ["en", "es"]

    def test_inactive_ad(self) -> None:
        ad = normalize_internal_ad(internal_ad("9", active=False))
        assert ad.status == "INACTIVE"

    def test_missing_id_raises(self) -> None:
        with pytest.raises(ValueError):
            normalize_internal_ad({"page_id": "1", "body": {"text": "no id"}})

    def test_malformed_fields_are_tolerated(self) -> None:
        raw = {
            "id": "111",
            "page_id": "1",
            "page_name": "X",
            "body": {"text": 123},  # non-string
            "languages": "not-a-list",
            "spend": "not-a-number",
            "ad_delivery_start_time": "garbage-date",
            "publisher_platforms": None,
        }
        ad = normalize_internal_ad(raw)
        assert ad.meta_ad_id == "111"
        assert ad.primary_text == "123"  # coerced
        assert ad.started_date is None  # bad date tolerated
        assert ad.spend is None
        assert ad.platforms == []

    def test_empty_result_does_not_crash(self) -> None:
        ad = normalize_internal_ad({"id": "1"})
        assert ad.primary_text is None
        assert ad.image_urls == []

    def test_unknown_status_degrades_to_none(self) -> None:
        raw = {"id": "1", "is_active": None}
        ad = normalize_internal_ad(raw)
        assert ad.status is None


class TestGraphNormalization:
    def test_basic(self) -> None:
        ad = normalize_graph_ad(legacy_ad("999"), country="DE")
        assert ad.meta_ad_id == "999"
        assert ad.status == "ACTIVE"
        assert ad.country == "DE"
        assert ad.spend_lower == 100.0
        assert ad.impressions_upper == 5000

    def test_missing_id_raises(self) -> None:
        with pytest.raises(ValueError):
            normalize_graph_ad({"page_id": "1"})


class TestRangeParsing:
    def test_text_ranges(self) -> None:
        from app.normalization import _parse_range_text

        assert _parse_range_text("9K-10K") == (9000, 10000)
        assert _parse_range_text(">1M") == (1_000_000, None)
        assert _parse_range_text("1K") == (1000, 1000)
        assert _parse_range_text("") == (None, None)
        assert _parse_range_text("garbage") == (None, None)