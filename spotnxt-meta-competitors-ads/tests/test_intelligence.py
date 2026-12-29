"""
Tests for Intelligence Service features:
- Ad Duration (Part 3)
- Creative Reuse (Part 4)
- Advertiser Scale (Part 5)
- Platform Signal (Part 6)
- Spend/Reach Estimation (Part 8)
- High-Signal Scoring (Part 9)
- Brand Resolution (Part 13)
- CSV Export (Part 18)
"""

import sys
import os
import importlib.util
import pytest
from datetime import datetime, timedelta, timezone

# Ensure project root is in path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Import intelligence service directly (bypass services/__init__.py which imports cv2)
_project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location(
    "intelligence_service_mod",
    os.path.join(_project_root, "services", "intelligence_service.py"),
)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)
IntelligenceService = _mod.IntelligenceService

from brand_config import (
    get_brand_config,
    get_known_page_id,
    validate_page_name,
    LENDING_BRANDS,
    KNOWN_LENDING_PAGES,
    SCORING_CONFIG,
)


# ── PART 3: AD DURATION ──

class TestAdDuration:
    def test_calculate_days_running_with_recent_date(self):
        now = datetime.now(timezone.utc)
        start = now - timedelta(days=10)
        result = IntelligenceService.calculate_days_running(start)
        assert result == 10

    def test_calculate_days_running_with_old_date(self):
        now = datetime.now(timezone.utc)
        start = now - timedelta(days=365)
        result = IntelligenceService.calculate_days_running(start)
        assert result == 365

    def test_calculate_days_running_none(self):
        assert IntelligenceService.calculate_days_running(None) == 0

    def test_calculate_days_running_today(self):
        now = datetime.now(timezone.utc)
        result = IntelligenceService.calculate_days_running(now)
        assert result == 0

    def test_parse_start_date_dd_mmm_yyyy(self):
        result = IntelligenceService.parse_start_date("15 Jan 2024")
        assert result is not None
        assert result.year == 2024
        assert result.month == 1
        assert result.day == 15

    def test_parse_start_date_iso(self):
        result = IntelligenceService.parse_start_date("2024-01-15")
        assert result is not None
        assert result.year == 2024

    def test_parse_start_date_na(self):
        assert IntelligenceService.parse_start_date("N/A") is None
        assert IntelligenceService.parse_start_date(None) is None
        assert IntelligenceService.parse_start_date("") is None

    def test_parse_start_date_invalid(self):
        assert IntelligenceService.parse_start_date("not-a-date") is None


# ── PART 4: CREATIVE REUSE ──

class TestCreativeReuse:
    def test_generate_creative_id_from_url(self):
        url = "https://scontent.fbcdn.net/v/t1.6435-9/12345.jpg?_nc_cat=1&ccb=123"
        cid = IntelligenceService.generate_creative_id(url)
        assert len(cid) == 16
        assert isinstance(cid, str)

    def test_generate_creative_id_normalizes_url(self):
        """Same URL with different tracking params should produce same creative_id."""
        url1 = "https://example.com/image.jpg?utm_source=fb&fbclid=abc"
        url2 = "https://example.com/image.jpg?utm_source=ig&fbclid=xyz"
        cid1 = IntelligenceService.generate_creative_id(url1)
        cid2 = IntelligenceService.generate_creative_id(url2)
        assert cid1 == cid2

    def test_generate_creative_id_from_copy_fallback(self):
        cid = IntelligenceService.generate_creative_id(None, "Same ad copy text")
        assert len(cid) == 16

    def test_generate_creative_id_unknown(self):
        cid = IntelligenceService.generate_creative_id(None, None)
        assert len(cid) == 16

    def test_normalize_media_url(self):
        url = "https://cdn.example.com/image.jpg?w=200&h=300&token=abc"
        result = IntelligenceService.normalize_media_url(url)
        assert "?" not in result
        assert result == "https://cdn.example.com/image.jpg"

    def test_normalize_media_url_none(self):
        assert IntelligenceService.normalize_media_url(None) is None


# ── PART 5: ADVERTISER SCALE (unit-level) ──

class TestAdvertiserScale:
    def test_normalize_platforms(self):
        raw = ["facebook", "Instagram", "fb", "Messenger"]
        result = IntelligenceService.normalize_platforms(raw)
        assert "Facebook" in result
        assert "Instagram" in result
        assert "Messenger" in result
        assert "Fb" not in result  # Should be merged to Facebook

    def test_normalize_platforms_dedup(self):
        raw = ["Facebook", "facebook", "FB"]
        result = IntelligenceService.normalize_platforms(raw)
        assert result.count("Facebook") == 1


# ── PART 8: SPEND ESTIMATION ──

class TestSpendEstimation:
    def test_estimate_spend_basic(self):
        result = IntelligenceService.estimate_spend(days_running=30)
        assert "estimated_spend" in result
        assert result["estimation_method"] == "daily_budget_range × days_running"
        assert result["estimation_inputs"]["days_running"] == 30
        assert "ESTIMATED" in result["disclaimer"]

    def test_estimate_spend_custom_budget(self):
        result = IntelligenceService.estimate_spend(
            days_running=10,
            min_daily_budget=1000,
            max_daily_budget=5000,
        )
        assert result["estimated_spend_min"] == 10000  # 1000 * 10
        assert result["estimated_spend_max"] == 50000  # 5000 * 10
        assert result["estimated_spend"] == 30000      # (10000 + 50000) / 2

    def test_estimate_spend_zero_days(self):
        result = IntelligenceService.estimate_spend(days_running=0)
        assert result["estimated_spend_min"] == SCORING_CONFIG["min_daily_budget_inr"]


# ── PART 9: HIGH-SIGNAL SCORING ──

class TestSignalScoring:
    def test_score_zero_signals(self):
        result = IntelligenceService.compute_signal_score()
        assert result["high_signal_score"] == 0
        assert result["signal_reasons"] == []

    def test_score_high_duration(self):
        result = IntelligenceService.compute_signal_score(days_running=100)
        assert result["high_signal_score"] > 20
        assert any("running 100 days" in r for r in result["signal_reasons"])

    def test_score_high_reuse(self):
        result = IntelligenceService.compute_signal_score(creative_reuse_count=20)
        assert result["high_signal_score"] > 20
        assert any("reused 20 times" in r for r in result["signal_reasons"])

    def test_score_large_advertiser(self):
        result = IntelligenceService.compute_signal_score(advertiser_active_ad_count=150)
        assert result["high_signal_score"] > 15
        assert any("150 active ads" in r for r in result["signal_reasons"])

    def test_score_actual_spend(self):
        result = IntelligenceService.compute_signal_score(has_actual_spend=True)
        assert result["high_signal_score"] >= 15
        assert any("actual Meta spend" in r for r in result["signal_reasons"])

    def test_score_combined_signals(self):
        result = IntelligenceService.compute_signal_score(
            days_running=100,
            creative_reuse_count=15,
            advertiser_active_ad_count=80,
            platform_count=3,
            has_actual_spend=True,
        )
        assert result["high_signal_score"] >= 80

    def test_score_capped_at_100(self):
        result = IntelligenceService.compute_signal_score(
            days_running=365,
            creative_reuse_count=50,
            advertiser_active_ad_count=500,
            platform_count=5,
            has_actual_spend=True,
        )
        assert result["high_signal_score"] <= 100

    def test_high_signal_creative_long_running_high_reuse(self):
        is_high, reasons = IntelligenceService.determine_high_signal_creative(
            days_running=45,
            creative_reuse_count=10,
            advertiser_active_ad_count=10,
        )
        assert is_high is True
        assert len(reasons) > 0

    def test_high_signal_creative_very_high_reuse(self):
        is_high, reasons = IntelligenceService.determine_high_signal_creative(
            days_running=5,
            creative_reuse_count=20,
            advertiser_active_ad_count=5,
        )
        assert is_high is True

    def test_not_high_signal_low_metrics(self):
        is_high, reasons = IntelligenceService.determine_high_signal_creative(
            days_running=3,
            creative_reuse_count=1,
            advertiser_active_ad_count=2,
        )
        assert is_high is False


# ── PART 13: BRAND RESOLUTION ──

class TestBrandResolution:
    def test_get_brand_config_known(self):
        config = get_brand_config("KreditBee")
        assert config["page_id"] == "106760462818498"
        assert config["page_name"] == "KreditBee"

    def test_get_brand_config_case_insensitive(self):
        config = get_brand_config("kreditbee")
        assert config["page_id"] == "106760462818498"

    def test_get_brand_config_unknown(self):
        config = get_brand_config("UnknownBrand123")
        assert config == {}

    def test_get_known_page_id(self):
        assert get_known_page_id("Moneyview") == "103762270812537"
        assert get_known_page_id("UnknownBrand") == ""

    def test_validate_page_exact_match(self):
        result = validate_page_name("KreditBee", "KreditBee")
        assert result["confidence"] == 1.0
        assert result["status"] == "CONFIRMED"

    def test_validate_page_variant_match(self):
        result = validate_page_name("KreditBee", "KreditBee Loans")
        assert result["confidence"] >= 0.9
        assert result["status"] == "CONFIRMED"

    def test_validate_page_no_match_rejected(self):
        result = validate_page_name("KreditBee", "Columbia Business School")
        assert result["confidence"] <= 0.3
        assert result["status"] == "REJECTED"

    def test_validate_page_unknown_brand(self):
        result = validate_page_name("RandomBrand", "RandomBrand Official")
        assert result["status"] == "REVIEW"

    def test_all_lending_brands_have_config(self):
        for brand in LENDING_BRANDS:
            config = get_brand_config(brand)
            assert config, f"Missing config for brand: {brand}"
            assert "page_id" in config, f"Missing page_id for brand: {brand}"
            assert "expected_name_variants" in config, f"Missing variants for brand: {brand}"


# ── PART 12: LENDING BRANDS ──

class TestLendingBrands:
    def test_original_10_brands_present(self):
        """The original 10 digital-lending brands must always be preserved."""
        expected_original = [
            "KreditBee", "Moneyview", "Navi", "Fibe", "Kissht",
            "CASHe", "Stashfin", "Lendingkart", "InCred", "LoanTap",
        ]
        for brand in expected_original:
            assert brand in LENDING_BRANDS, f"Original brand missing: {brand}"

    def test_brand_names(self):
        expected = [
            "KreditBee", "Moneyview", "Navi", "Fibe", "Kissht",
            "CASHe", "Stashfin", "Lendingkart", "InCred", "LoanTap",
            # IIFL Finance competitors
            "Muthoot Finance", "Manappuram Finance", "Muthoot Fincorp",
            "Bajaj Housing Finance", "Rupeek",
            # Tata Capital competitors
            "Bajaj Finserv", "Piramal Finance", "SMFG India Credit",
            "Aditya Birla Finance",
        ]
        assert LENDING_BRANDS == expected

    def test_all_brands_have_known_pages(self):
        for brand in LENDING_BRANDS:
            key = brand.lower()
            assert key in KNOWN_LENDING_PAGES, f"Missing known page for: {brand}"


# ── SCORING CONFIG ──

class TestScoringConfig:
    def test_weights_sum_to_100(self):
        total = (
            SCORING_CONFIG["weight_days_running"]
            + SCORING_CONFIG["weight_creative_reuse"]
            + SCORING_CONFIG["weight_advertiser_scale"]
            + SCORING_CONFIG["weight_platform_count"]
            + SCORING_CONFIG["weight_has_actual_spend"]
        )
        assert total == 100

    def test_thresholds_are_positive(self):
        assert SCORING_CONFIG["long_running_days"] > 0
        assert SCORING_CONFIG["high_reuse_count"] > 0
        assert SCORING_CONFIG["large_advertiser_count"] > 0
        assert SCORING_CONFIG["min_daily_budget_inr"] > 0
        assert SCORING_CONFIG["max_daily_budget_inr"] > SCORING_CONFIG["min_daily_budget_inr"]
