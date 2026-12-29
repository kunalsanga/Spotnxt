"""Unit tests for scripts/export_ads.py (TASK 4/15).

Verifies the required ad-level export columns, the ad_library_url vs
landing_url separation, and row construction from stored fixture ads.
"""
from __future__ import annotations

import csv
import io
import sys
from pathlib import Path

import pytest
from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.export_ads import EXPORT_COLUMNS, build_rows, write_csv


REQUIRED_COLUMNS = {
    "requested_brand", "verified_brand_name", "brand_verification_status",
    "brand_match_confidence", "d2c_status", "d2c_confidence",
    "page_name", "page_id", "page_url",
    "meta_ad_id", "ad_library_url",
    "primary_text", "headline", "description", "cta",
    "landing_url", "image_url", "video_url",
    "start_date", "end_date", "platforms", "languages",
    "spend_lower", "impressions_lower", "currency",
    "media_file", "media_sha256", "data_source",
}


class TestExportColumns:
    def test_all_required_columns_present(self) -> None:
        assert REQUIRED_COLUMNS.issubset(set(EXPORT_COLUMNS))

    def test_url_columns_are_separate(self) -> None:
        """ad_library_url (Meta) and landing_url (advertiser site) must be
        distinct columns - never merged."""
        assert "ad_library_url" in EXPORT_COLUMNS
        assert "landing_url" in EXPORT_COLUMNS
        assert EXPORT_COLUMNS.index("ad_library_url") != EXPORT_COLUMNS.index("landing_url")


class TestBuildRows:
    async def test_rows_carry_brand_verification_and_urls(
        self, session_factory, tmp_path
    ) -> None:
        """End-to-end: insert a live ad with both URLs and export it."""
        from app.models import Ad, Brand
        from datetime import datetime, timezone

        async with session_factory() as session:
            brand = Brand(
                name="Export Test Brand",
                page_id="88001",
                page_name="Export Test Brand Official",
                brand_verification_status="CONFIRMED",
                brand_match_confidence=0.95,
                d2c_status="D2C",
                d2c_confidence=0.8,
                data_source="fixture",
            )
            session.add(brand)
            await session.flush()
            ad = Ad(
                meta_ad_id="export_test_001",
                brand_id=brand.id,
                page_id="88001",
                page_name="Export Test Brand Official",
                primary_text="Buy our thing",
                headline="Best thing",
                cta="SHOP_NOW",
                landing_url="https://example.com/product",
                ad_library_url="https://www.facebook.com/ads/library/?id=export_test_001",
                image_url="https://scontent.example.net/img.jpg",
                started_date=datetime(2026, 1, 1, tzinfo=timezone.utc),
                platforms=["FB", "IG"],
                data_source="fixture",
            )
            session.add(ad)
            await session.commit()
            brand_id, ad_id = brand.id, ad.id

        rows = await build_rows(session_factory, source="fixture")
        row = next(r for r in rows if r["meta_ad_id"] == "export_test_001")

        assert row["requested_brand"] == "Export Test Brand"
        assert row["verified_brand_name"] == "Export Test Brand Official"
        assert row["brand_verification_status"] == "CONFIRMED"
        assert row["brand_match_confidence"] == 0.95
        assert row["d2c_status"] == "D2C"
        # URL separation
        assert row["ad_library_url"].endswith("id=export_test_001")
        assert row["landing_url"] == "https://example.com/product"
        assert row["ad_library_url"] != row["landing_url"]

        # Cleanup
        async with session_factory() as session:
            ad = await session.get(Ad, ad_id)
            if ad:
                await session.delete(ad)
            brand = await session.get(Brand, brand_id)
            if brand:
                await session.delete(brand)
            await session.commit()

    async def test_write_csv_produces_clickable_urls(self, session_factory, tmp_path) -> None:
        from app.models import Ad, Brand
        from datetime import datetime, timezone

        async with session_factory() as session:
            brand = Brand(
                name="CSV Brand", page_id="88002", data_source="fixture",
                brand_verification_status="CONFIRMED",
            )
            session.add(brand)
            await session.flush()
            ad = Ad(
                meta_ad_id="csv_test_001",
                brand_id=brand.id,
                page_id="88002",
                ad_library_url="https://www.facebook.com/ads/library/?id=csv_test_001",
                landing_url="https://shop.example.com",
                started_date=datetime(2026, 2, 1, tzinfo=timezone.utc),
                data_source="fixture",
            )
            session.add(ad)
            await session.commit()
            ad_id, brand_id = ad.id, brand.id

        rows = await build_rows(session_factory, source="fixture")
        out_path = tmp_path / "export.csv"
        write_csv(rows, str(out_path))

        with open(out_path, encoding="utf-8-sig") as fh:
            reader = csv.DictReader(fh)
            assert set(reader.fieldnames or []) == set(EXPORT_COLUMNS)
            matching = [r for r in reader if r["meta_ad_id"] == "csv_test_001"]
        assert len(matching) == 1
        assert matching[0]["ad_library_url"].startswith("https://www.facebook.com/ads/library/")
        assert matching[0]["landing_url"] == "https://shop.example.com"

        # Cleanup
        async with session_factory() as session:
            ad = await session.get(Ad, ad_id)
            if ad:
                await session.delete(ad)
            brand = await session.get(Brand, brand_id)
            if brand:
                await session.delete(brand)
            await session.commit()