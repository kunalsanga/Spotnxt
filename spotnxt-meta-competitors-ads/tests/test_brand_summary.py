"""
Tests for Brand-Level Intelligence Summary (brand_intelligence table).

Covers:
- Correct ad count per brand (total vs active)
- Correct estimated spend aggregation (estimates ONLY)
- actual_spend kept strictly separate from estimated spend
- Top/high-signal ad selection by derived high_signal_score
- Brands with zero ads
- Repeated refresh does not create duplicate summaries (idempotent upsert)
- Legacy competitor_id alias resolution ('increed' -> 'InCred')

Tests exercise the real IntelligenceService.refresh_brand_summary logic through
a fake async session (no live DB required), consistent with the existing
unit-test style in this project.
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

from brand_config import get_canonical_brand_name, get_brand_db_keys, LENDING_BRANDS


# ─────────────────────────────────────────────
# Fake async session infrastructure
# ─────────────────────────────────────────────

class FakeAd:
    """Mimics CompetitorAdStaging fields used by refresh_brand_summary."""

    def __init__(self, ad_id, competitor_id, is_active=True, high_signal_score=None,
                 estimated_spend=None, actual_spend=None, days_running=1,
                 creative_id=None, headline=None, high_signal_creative=False,
                 platforms=None, creative_reuse_count=1, start_date=None,
                 end_date=None):
        self.ad_id = ad_id
        self.competitor_id = competitor_id
        self.is_active = is_active
        self.high_signal_score = high_signal_score
        self.estimated_spend = estimated_spend
        self.actual_spend = actual_spend
        self.days_running = days_running
        self.days_active = days_running
        self.creative_id = creative_id
        self.headline = headline
        self.high_signal_creative = high_signal_creative
        self.platforms = platforms
        self.creative_reuse_count = creative_reuse_count
        self.start_date = start_date
        self.end_date = end_date
        self.page_name = competitor_id
        self.ad_copy_text = None
        self.cta_type = "Learn More"
        self.landing_url = None
        self.media_type = "image"
        self.image_url = None
        self.video_url = None
        self.ad_library_url = None


class FakeBrandIntelligenceRow:
    """Mimics a BrandIntelligence ORM row."""

    def __init__(self, brand):
        self.id = None
        self.brand = brand
        self.niche = None
        self.country_code = None
        self.total_collected_ads = 0
        self.active_ads = 0
        self.inactive_ads = 0
        self.unique_creatives = 0
        self.estimated_total_spend = None
        self.estimated_spend_ads_counted = 0
        self.actual_spend_ads_count = 0
        self.actual_spend_available = False
        self.avg_days_running = None
        self.max_days_running = None
        self.avg_high_signal_score = None
        self.max_high_signal_score = None
        self.high_signal_ads_count = 0
        self.top_ads_count = 0
        self.top_ads = []
        self.platforms = []
        self.last_collection_at = None
        self.updated_at = None


class FakeResult:
    """Mimics a SQLAlchemy Result for the queries refresh_brand_summary issues."""

    def __init__(self, rows, scalar=None):
        self._rows = rows
        self._scalar = scalar

    def scalars(self):
        return self

    def all(self):
        return list(self._rows)

    def first(self):
        return self._rows[0] if self._rows else None

    def scalar(self):
        return self._scalar

    def scalar_one_or_none(self):
        return self._rows[0] if self._rows else None


class FakeSession:
    """
    Fake AsyncSession:
    - executes count queries against an in-memory ad list
    - stores BrandIntelligence rows in a dict keyed by brand
    - respects brand-related bind params on brand_intelligence queries
    - flush() is a no-op (service is flush-only; caller commits)
    """

    def __init__(self, ads):
        self.ads = ads
        self.summary_rows = {}  # brand_lower -> FakeBrandIntelligenceRow

    @staticmethod
    def _stmt_params(stmt):
        """Extract bind parameters from a compiled SQLAlchemy statement."""
        try:
            return stmt.compile().params or {}
        except Exception:
            return {}

    async def execute(self, stmt):
        stmt_str = str(stmt).lower()
        params = self._stmt_params(stmt)

        if "brand_intelligence" in stmt_str:
            # Respect brand filters (bind params named like 'brand_1').
            # ILIKE without wildcards == case-insensitive equality.
            brand_vals = {
                str(v).lower()
                for k, v in params.items()
                if k.lower().startswith("brand")
            }
            if brand_vals:
                rows = [
                    r for r in self.summary_rows.values()
                    if r.brand.lower() in brand_vals
                ]
            else:
                rows = list(self.summary_rows.values())
            return FakeResult(rows)

        if "count(" in stmt_str:
            # Ad count query — respect competitor_id filter if present
            competitor_vals = {
                str(v).lower()
                for k, v in params.items()
                if "competitor" in k.lower()
            }
            count = sum(
                1 for a in self.ads
                if (not competitor_vals or a.competitor_id.lower() in competitor_vals)
            )
            return FakeResult([], scalar=count)

        if "distinct" in stmt_str and "competitor_id" in stmt_str:
            # Handle select(CompetitorAdStaging.competitor_id).distinct()
            distinct_ids = list(set(a.competitor_id for a in self.ads))
            return FakeResult(distinct_ids)

        # Ad select query — respect competitor_id filter if present
        competitor_vals = {
            str(v).lower()
            for k, v in params.items()
            if "competitor" in k.lower()
        }
        rows = [
            a for a in self.ads
            if (not competitor_vals or a.competitor_id.lower() in competitor_vals)
        ]
        return FakeResult(rows)

    def add(self, obj):
        self.summary_rows[obj.brand.lower()] = obj

    async def delete(self, obj):
        self.summary_rows.pop(obj.brand.lower(), None)

    async def flush(self):
        # Simulate onupdate/updated_at by stamping now
        for row in self.summary_rows.values():
            row.updated_at = datetime.now(timezone.utc)

    async def refresh(self, obj):
        # Real session reloads server-generated columns after flush; no-op here
        return None


# ─────────────────────────────────────────────
# Fixtures
# ─────────────────────────────────────────────

def make_brand_ads(brand="kreditbee"):
    """6 active ads with distinct scores/spends + 2 inactive."""
    now = datetime.now(timezone.utc)
    ads = [
        FakeAd("ad_1", brand, high_signal_score=90, estimated_spend=10000.0,
               days_running=100, creative_id="c1", headline="Long runner",
               high_signal_creative=True, platforms=["Facebook", "Instagram"],
               creative_reuse_count=12, start_date=now - timedelta(days=100)),
        FakeAd("ad_2", brand, high_signal_score=75, estimated_spend=5000.0,
               days_running=60, creative_id="c2", headline="Mid runner",
               high_signal_creative=True, platforms=["Facebook"],
               creative_reuse_count=7, start_date=now - timedelta(days=60)),
        FakeAd("ad_3", brand, high_signal_score=75, estimated_spend=5000.0,
               days_running=45, creative_id="c3", headline="Tied score",
               creative_reuse_count=5, start_date=now - timedelta(days=45)),
        FakeAd("ad_4", brand, high_signal_score=40, estimated_spend=2500.0,
               days_running=20, creative_id="c4", creative_reuse_count=2),
        FakeAd("ad_5", brand, high_signal_score=20, estimated_spend=None,
               days_running=10, creative_id="c5"),  # no estimate
        FakeAd("ad_6", brand, high_signal_score=10, estimated_spend=1000.0,
               days_running=5, creative_id="c5", actual_spend="₹1.00 - ₹10,000.00"),
        # Inactive rows — counted in total_collected_ads, excluded from active metrics
        FakeAd("ad_7", brand, is_active=False, high_signal_score=99,
               estimated_spend=999999.0, days_running=500, creative_id="c9"),
        FakeAd("ad_8", brand, is_active=False, days_running=400, creative_id="c10"),
    ]
    return ads


# ─────────────────────────────────────────────
# Tests: Ad counts
# ─────────────────────────────────────────────

class TestBrandSummaryCounts:
    @pytest.mark.asyncio
    async def test_total_collected_ads_counts_all_rows(self):
        session = FakeSession(make_brand_ads("kreditbee"))
        summary = await IntelligenceService.refresh_brand_summary(session, "kreditbee")
        # 6 currently-active + 2 inactive = 8 collected
        assert summary["total_collected_ads"] == 8

    @pytest.mark.asyncio
    async def test_active_ads_excludes_inactive(self):
        session = FakeSession(make_brand_ads("kreditbee"))
        summary = await IntelligenceService.refresh_brand_summary(session, "kreditbee")
        assert summary["active_ads"] == 6

    @pytest.mark.asyncio
    async def test_unique_creatives_counts_active_distinct(self):
        session = FakeSession(make_brand_ads("kreditbee"))
        summary = await IntelligenceService.refresh_brand_summary(session, "kreditbee")
        # Active ads use c1, c2, c3, c4, c5 (ad_5 & ad_6 share c5) = 5 unique
        assert summary["unique_creatives"] == 5


# ─────────────────────────────────────────────
# Tests: Estimated spend aggregation
# ─────────────────────────────────────────────

class TestEstimatedSpendAggregation:
    @pytest.mark.asyncio
    async def test_estimated_total_spend_sums_active_only(self):
        session = FakeSession(make_brand_ads("kreditbee"))
        summary = await IntelligenceService.refresh_brand_summary(session, "kreditbee")
        # Active estimated spends: 10000 + 5000 + 5000 + 2500 + (none) + 1000 = 23500
        # Inactive ad_7's 999999.0 must NOT be included
        assert summary["estimated_total_spend"] == 23500.0

    @pytest.mark.asyncio
    async def test_estimated_spend_ads_counted(self):
        session = FakeSession(make_brand_ads("kreditbee"))
        summary = await IntelligenceService.refresh_brand_summary(session, "kreditbee")
        # 5 of 6 active ads have estimated_spend
        assert summary["estimated_spend_ads_counted"] == 5

    @pytest.mark.asyncio
    async def test_estimated_spend_ignores_inactive_ads(self):
        ads = [
            FakeAd("a1", "navi", estimated_spend=100.0),
            FakeAd("a2", "navi", is_active=False, estimated_spend=999999.0),
        ]
        session = FakeSession(ads)
        summary = await IntelligenceService.refresh_brand_summary(session, "navi")
        assert summary["estimated_total_spend"] == 100.0


# ─────────────────────────────────────────────
# Tests: actual vs estimated spend separation
# ─────────────────────────────────────────────

class TestActualSpendSeparation:
    @pytest.mark.asyncio
    async def test_actual_spend_not_merged_into_estimated(self):
        session = FakeSession(make_brand_ads("kreditbee"))
        summary = await IntelligenceService.refresh_brand_summary(session, "kreditbee")
        # ad_6 has actual_spend "₹1.00 - ₹10,000.00" — its value must never be
        # added to estimated_total_spend (which is 23500.0 from estimates only)
        assert summary["actual_spend_ads_count"] == 1
        assert summary["actual_spend_available"] is True
        assert summary["estimated_total_spend"] == 23500.0

    @pytest.mark.asyncio
    async def test_actual_spend_unavailable_flag(self):
        ads = [FakeAd("a1", "navi", estimated_spend=500.0)]
        session = FakeSession(ads)
        summary = await IntelligenceService.refresh_brand_summary(session, "navi")
        assert summary["actual_spend_ads_count"] == 0
        assert summary["actual_spend_available"] is False
        assert summary["estimated_total_spend"] == 500.0

    @pytest.mark.asyncio
    async def test_actual_spend_string_never_summed(self):
        """Actual spend is a Meta-reported range STRING; must not alter numeric totals."""
        ads = [
            FakeAd("a1", "fibe", estimated_spend=1000.0, actual_spend="₹50,000.00 - ₹100,000.00"),
            FakeAd("a2", "fibe", estimated_spend=1000.0, actual_spend="₹1.00 - ₹5,000.00"),
        ]
        session = FakeSession(ads)
        summary = await IntelligenceService.refresh_brand_summary(session, "fibe")
        assert summary["estimated_total_spend"] == 2000.0
        assert summary["actual_spend_ads_count"] == 2
        assert summary["actual_spend_available"] is True
        # Top-ads snapshot also keeps actual_spend as a separate string field
        top_actual = [t.get("actual_spend") for t in summary["top_ads"]]
        assert "₹50,000.00 - ₹100,000.00" in top_actual


# ─────────────────────────────────────────────
# Tests: Top / high-signal ad selection
# ─────────────────────────────────────────────

class TestTopAdSelection:
    @pytest.mark.asyncio
    async def test_top_ads_ranked_by_high_signal_score(self):
        session = FakeSession(make_brand_ads("kreditbee"))
        summary = await IntelligenceService.refresh_brand_summary(session, "kreditbee")
        scores = [t["high_signal_score"] for t in summary["top_ads"]]
        assert scores == sorted(scores, reverse=True)
        assert scores[0] == 90  # ad_1
        assert summary["top_ads"][0]["ad_id"] == "ad_1"

    @pytest.mark.asyncio
    async def test_inactive_ads_never_in_top_ads(self):
        session = FakeSession(make_brand_ads("kreditbee"))
        summary = await IntelligenceService.refresh_brand_summary(session, "kreditbee")
        top_ids = [t["ad_id"] for t in summary["top_ads"]]
        assert "ad_7" not in top_ids  # inactive, score 99 — must be excluded
        assert "ad_8" not in top_ids

    @pytest.mark.asyncio
    async def test_top_ads_carry_identifying_info(self):
        session = FakeSession(make_brand_ads("kreditbee"))
        summary = await IntelligenceService.refresh_brand_summary(session, "kreditbee")
        top = summary["top_ads"][0]
        assert top["ad_id"] == "ad_1"
        assert top["creative_id"] == "c1"
        assert top["headline"] == "Long runner"
        assert top["days_running"] == 100
        assert top["rank"] == 1
        # Must be explicit these are derived high-signal ads, NOT Meta 'top performing'
        assert "NOT Meta-reported" in (top.get("signal_note") or "")

    @pytest.mark.asyncio
    async def test_top_ads_count_matches_snapshot(self):
        session = FakeSession(make_brand_ads("kreditbee"))
        summary = await IntelligenceService.refresh_brand_summary(session, "kreditbee")
        assert summary["top_ads_count"] == len(summary["top_ads"])

    @pytest.mark.asyncio
    async def test_max_high_signal_score(self):
        session = FakeSession(make_brand_ads("kreditbee"))
        summary = await IntelligenceService.refresh_brand_summary(session, "kreditbee")
        # Active max is 90 (ad_7's 99 is inactive)
        assert summary["max_high_signal_score"] == 90

    @pytest.mark.asyncio
    async def test_high_signal_ads_count(self):
        session = FakeSession(make_brand_ads("kreditbee"))
        summary = await IntelligenceService.refresh_brand_summary(session, "kreditbee")
        assert summary["high_signal_ads_count"] == 2  # ad_1, ad_2

    @pytest.mark.asyncio
    async def test_avg_high_signal_score(self):
        session = FakeSession(make_brand_ads("kreditbee"))
        summary = await IntelligenceService.refresh_brand_summary(session, "kreditbee")
        expected = round((90 + 75 + 75 + 40 + 20 + 10) / 6, 1)
        assert summary["avg_high_signal_score"] == expected


# ─────────────────────────────────────────────
# Tests: Duration stats
# ─────────────────────────────────────────────

class TestDurationStats:
    @pytest.mark.asyncio
    async def test_avg_and_max_days_running(self):
        session = FakeSession(make_brand_ads("kreditbee"))
        summary = await IntelligenceService.refresh_brand_summary(session, "kreditbee")
        assert summary["avg_days_running"] == round((100 + 60 + 45 + 20 + 10 + 5) / 6, 1)
        assert summary["max_days_running"] == 100  # inactive 500-day ad excluded


# ─────────────────────────────────────────────
# Tests: Zero-ads brands
# ─────────────────────────────────────────────

class TestZeroAdsBrands:
    @pytest.mark.asyncio
    async def test_zero_ads_summary_is_written(self):
        session = FakeSession([])
        summary = await IntelligenceService.refresh_brand_summary(session, "Navi")
        assert summary["brand"] == "Navi"
        assert summary["total_collected_ads"] == 0
        assert summary["active_ads"] == 0
        assert summary["unique_creatives"] == 0

    @pytest.mark.asyncio
    async def test_zero_ads_spend_is_zero_not_null(self):
        session = FakeSession([])
        summary = await IntelligenceService.refresh_brand_summary(session, "Navi")
        assert summary["estimated_total_spend"] == 0.0
        assert summary["actual_spend_available"] is False

    @pytest.mark.asyncio
    async def test_zero_ads_averages_are_none(self):
        """Averages are not calculable with no data — None, not 0."""
        session = FakeSession([])
        summary = await IntelligenceService.refresh_brand_summary(session, "Navi")
        assert summary["avg_days_running"] is None
        assert summary["max_days_running"] is None
        assert summary["avg_high_signal_score"] is None
        assert summary["max_high_signal_score"] is None

    @pytest.mark.asyncio
    async def test_zero_ads_has_no_top_ads(self):
        session = FakeSession([])
        summary = await IntelligenceService.refresh_brand_summary(session, "Navi")
        assert summary["top_ads"] == []
        assert summary["top_ads_count"] == 0

    @pytest.mark.asyncio
    async def test_unknown_brand_gets_summary_row(self):
        session = FakeSession([])
        summary = await IntelligenceService.refresh_brand_summary(session, "SomeNewBrand")
        assert summary["brand"] == "SomeNewBrand"
        assert summary["total_collected_ads"] == 0


# ─────────────────────────────────────────────
# Tests: Currently-active determination (end-date / status aware)
# ─────────────────────────────────────────────

class TestCurrentlyActiveDetermination:
    def test_no_end_date_active_flag_is_currently_active(self):
        """No end_date + source lists active -> active (rule 2)."""
        ad = FakeAd("a1", "navi", is_active=True, end_date=None)
        assert IntelligenceService.is_ad_currently_active(ad) is True

    def test_expired_end_date_is_not_active_even_if_flagged(self):
        """end_date in the past -> NOT active, even when is_active is still True."""
        now = datetime.now(timezone.utc)
        ad = FakeAd("a2", "navi", is_active=True, end_date=now - timedelta(days=1))
        assert IntelligenceService.is_ad_currently_active(ad) is False

    def test_future_end_date_is_active(self):
        now = datetime.now(timezone.utc)
        ad = FakeAd("a3", "navi", is_active=True, end_date=now + timedelta(days=7))
        assert IntelligenceService.is_ad_currently_active(ad) is True

    def test_naive_end_date_handled(self):
        """DB may return naive datetimes; must be treated as UTC for comparison."""
        ad = FakeAd("a4", "navi", is_active=True,
                    end_date=datetime.now() - timedelta(days=1))  # naive
        assert IntelligenceService.is_ad_currently_active(ad) is False

    def test_inactive_flag_and_no_end_date_is_not_active(self):
        ad = FakeAd("a5", "navi", is_active=False, end_date=None)
        assert IntelligenceService.is_ad_currently_active(ad) is False

    @pytest.mark.asyncio
    async def test_expired_ads_excluded_from_active_metrics(self):
        """An expired ad is counted as collected+inactive; active metrics exclude it."""
        now = datetime.now(timezone.utc)
        ads = [
            FakeAd("live1", "navi", high_signal_score=50, estimated_spend=1000.0, days_running=30),
            FakeAd("expired1", "navi", is_active=True, end_date=now - timedelta(days=2),
                   high_signal_score=90, estimated_spend=50000.0, days_running=365),
        ]
        session = FakeSession(ads)
        summary = await IntelligenceService.refresh_brand_summary(session, "navi")
        assert summary["total_collected_ads"] == 2
        assert summary["active_ads"] == 1
        assert summary["inactive_ads"] == 1
        assert summary["estimated_total_spend"] == 1000.0  # expired ad's 50k excluded
        assert summary["max_high_signal_score"] == 50
        top_ids = [t["ad_id"] for t in summary["top_ads"]]
        assert top_ids == ["live1"]

    @pytest.mark.asyncio
    async def test_all_expired_brand_shows_zero_active(self):
        now = datetime.now(timezone.utc)
        ads = [
            FakeAd("e1", "cashe", is_active=True, end_date=now - timedelta(days=30)),
            FakeAd("e2", "cashe", is_active=True, end_date=now - timedelta(days=10)),
        ]
        session = FakeSession(ads)
        summary = await IntelligenceService.refresh_brand_summary(session, "cashe")
        assert summary["total_collected_ads"] == 2
        assert summary["active_ads"] == 0
        assert summary["inactive_ads"] == 2
        assert summary["estimated_total_spend"] == 0.0
        assert summary["top_ads"] == []

    @pytest.mark.asyncio
    async def test_inactive_counts_all_non_running_rows(self):
        now = datetime.now(timezone.utc)
        ads = [
            FakeAd("live", "fibe", is_active=True),
            FakeAd("flagged_off", "fibe", is_active=False),
            FakeAd("expired", "fibe", is_active=True, end_date=now - timedelta(days=1)),
        ]
        session = FakeSession(ads)
        summary = await IntelligenceService.refresh_brand_summary(session, "fibe")
        assert summary["total_collected_ads"] == 3
        assert summary["active_ads"] == 1
        assert summary["inactive_ads"] == 2  # flagged-off + expired


class TestOverallActiveAdTotal:
    @pytest.mark.asyncio
    async def test_sum_active_ads_across_all_brands(self):
        """Overall TOTAL ACTIVE ADS = SUM(active_ads) across all 10 lending brands."""
        session = FakeSession([])
        # Give 3 brands some live ads; rest stay zero
        session.ads = [
            FakeAd("kb1", "kreditbee", estimated_spend=100.0, days_running=30),
            FakeAd("kb2", "kreditbee", estimated_spend=100.0, days_running=10),
            FakeAd("mv1", "moneyview", estimated_spend=100.0, days_running=30),
            FakeAd("fibe1", "fibe", estimated_spend=100.0, days_running=30),
        ]
        summaries = await IntelligenceService.refresh_all_brand_summaries(session)
        total_active = sum(s["active_ads"] for s in summaries)
        total_collected = sum(s["total_collected_ads"] for s in summaries)
        assert total_active == 4
        assert total_collected == 4
        assert len(summaries) == len(LENDING_BRANDS)

    @pytest.mark.asyncio
    async def test_total_active_plus_inactive_equals_collected(self):
        session = FakeSession(make_brand_ads("kreditbee"))
        summary = await IntelligenceService.refresh_brand_summary(session, "kreditbee")
        assert summary["active_ads"] + summary["inactive_ads"] == summary["total_collected_ads"]

    @pytest.mark.asyncio
    async def test_zero_ad_brands_remain_zero(self):
        session = FakeSession([])
        summaries = await IntelligenceService.refresh_all_brand_summaries(session)
        zero_brands = [s for s in summaries if s["total_collected_ads"] == 0]
        assert len(zero_brands) == len(LENDING_BRANDS)  # fixture has no ads
        for s in zero_brands:
            assert s["active_ads"] == 0
            assert s["inactive_ads"] == 0
            assert s["estimated_total_spend"] == 0.0


# ─────────────────────────────────────────────
# Tests: Idempotent refresh (no duplicates)
# ─────────────────────────────────────────────

class TestIdempotentRefresh:
    @pytest.mark.asyncio
    async def test_repeated_refresh_does_not_duplicate(self):
        session = FakeSession(make_brand_ads("kreditbee"))

        first = await IntelligenceService.refresh_brand_summary(session, "kreditbee")
        assert len(session.summary_rows) == 1

        # Change data and refresh again
        session.ads[0].high_signal_score = 95
        second = await IntelligenceService.refresh_brand_summary(session, "kreditbee")

        # Still exactly ONE summary row for the brand
        assert len(session.summary_rows) == 1
        # Values updated in place, not duplicated
        assert second["max_high_signal_score"] == 95
        assert second["brand"] == first["brand"]

    @pytest.mark.asyncio
    async def test_refresh_updates_values_in_place(self):
        session = FakeSession(make_brand_ads("kreditbee"))
        await IntelligenceService.refresh_brand_summary(session, "kreditbee")

        # Simulate ads being deactivated
        for ad in session.ads:
            ad.is_active = False
        refreshed = await IntelligenceService.refresh_brand_summary(session, "kreditbee")

        assert len(session.summary_rows) == 1
        assert refreshed["active_ads"] == 0
        assert refreshed["total_collected_ads"] == 8
        assert refreshed["inactive_ads"] == 8
        assert refreshed["estimated_total_spend"] == 0.0

    @pytest.mark.asyncio
    async def test_refresh_all_lending_brands_one_row_each(self):
        session = FakeSession([])
        summaries = await IntelligenceService.refresh_all_brand_summaries(session)
        assert len(summaries) == len(LENDING_BRANDS)
        # 10 distinct brands -> 10 distinct rows, none duplicated
        assert len(session.summary_rows) == len(LENDING_BRANDS)
        # Run again — still exactly 10 rows
        await IntelligenceService.refresh_all_brand_summaries(session)
        assert len(session.summary_rows) == len(LENDING_BRANDS)


# ─────────────────────────────────────────────
# Tests: Alias resolution (legacy competitor_ids)
# ─────────────────────────────────────────────

class TestAliasResolution:
    def test_canonical_name_mapping(self):
        assert get_canonical_brand_name("InCred") == "InCred"
        assert get_canonical_brand_name("increed") == "InCred"  # legacy script key
        assert get_canonical_brand_name("KREDITBEE") == "KreditBee"
        assert get_canonical_brand_name("UnknownBrand") == "UnknownBrand"

    def test_db_keys_include_legacy_aliases(self):
        keys = get_brand_db_keys("InCred")
        assert "incred" in keys
        assert "increed" in keys  # legacy alias included

    @pytest.mark.asyncio
    async def test_summary_uses_canonical_name_for_alias_ads(self):
        """Ads stored under legacy 'increed' must roll up into 'InCred' summary."""
        session = FakeSession([
            FakeAd("a1", "increed", high_signal_score=50, estimated_spend=1000.0, days_running=30),
        ])
        summary = await IntelligenceService.refresh_brand_summary(session, "InCred")
        assert summary["brand"] == "InCred"
        assert summary["active_ads"] == 1

    @pytest.mark.asyncio
    async def test_alias_refresh_adopts_existing_row(self):
        """If a row was previously stored under a legacy alias name, refresh adopts it."""
        session = FakeSession(make_brand_ads("increed"))
        legacy = FakeBrandIntelligenceRow("increed")
        session.summary_rows["increed"] = legacy

        summary = await IntelligenceService.refresh_brand_summary(session, "increed")
        assert summary["brand"] == "InCred"
        assert len(session.summary_rows) == 1  # no duplicate created


# ─────────────────────────────────────────────
# Tests: Read helpers
# ─────────────────────────────────────────────

class TestReadHelpers:
    @pytest.mark.asyncio
    async def test_get_all_brand_summaries_shape(self):
        session = FakeSession([])
        await IntelligenceService.refresh_all_brand_summaries(session)
        summaries = await IntelligenceService.get_all_brand_summaries(session)
        assert len(summaries) == len(LENDING_BRANDS)
        assert all("brand" in s and "total_collected_ads" in s and "active_ads" in s and "inactive_ads" in s for s in summaries)

    @pytest.mark.asyncio
    async def test_get_brand_summary_found(self):
        session = FakeSession(make_brand_ads("kreditbee"))
        await IntelligenceService.refresh_brand_summary(session, "kreditbee")
        found = await IntelligenceService.get_brand_summary(session, "KreditBee")
        assert found is not None
        assert found["brand"] == "KreditBee"

    @pytest.mark.asyncio
    async def test_get_brand_summary_missing_returns_none(self):
        session = FakeSession([])
        found = await IntelligenceService.get_brand_summary(session, "NeverCollected")
        assert found is None

    @pytest.mark.asyncio
    async def test_get_brand_summary_top_ads(self):
        session = FakeSession(make_brand_ads("kreditbee"))
        await IntelligenceService.refresh_brand_summary(session, "kreditbee")
        top_ads = await IntelligenceService.get_brand_summary_top_ads(session, "kreditbee")
        assert isinstance(top_ads, list)
        assert len(top_ads) > 0
        assert top_ads[0]["ad_id"] == "ad_1"

    @pytest.mark.asyncio
    async def test_get_brand_summary_top_ads_missing_returns_none(self):
        session = FakeSession([])
        result = await IntelligenceService.get_brand_summary_top_ads(session, "NeverCollected")
        assert result is None


# ─────────────────────────────────────────────
# Tests: Serializer (unit-level)
# ─────────────────────────────────────────────

class TestSerializers:
    def test_serialize_top_ad_fields(self):
        ad = FakeAd("ad_x", "navi", high_signal_score=77, estimated_spend=1234.5,
                    actual_spend="₹1.00 - ₹10.00", days_running=33,
                    creative_id="cx", headline="Test headline")
        entry = IntelligenceService._serialize_top_ad(rank=2, ad=ad)
        assert entry["rank"] == 2
        assert entry["ad_id"] == "ad_x"
        assert entry["creative_id"] == "cx"
        assert entry["headline"] == "Test headline"
        assert entry["days_running"] == 33
        assert entry["high_signal_score"] == 77
        assert entry["estimated_spend"] == 1234.5
        assert entry["actual_spend"] == "₹1.00 - ₹10.00"  # untouched string
        assert "NOT Meta-reported" in entry["signal_note"]

    def test_serialize_brand_summary_fields(self):
        row = FakeBrandIntelligenceRow("Navi")
        row.total_collected_ads = 5
        row.active_ads = 4
        row.inactive_ads = 1
        row.estimated_total_spend = 999.99
        row.actual_spend_available = True
        row.top_ads = [{"rank": 1, "ad_id": "a"}]
        row.top_ads_count = 1
        data = IntelligenceService._serialize_brand_summary(row)
        assert data["brand"] == "Navi"
        assert data["total_collected_ads"] == 5
        assert data["active_ads"] == 4
        assert data["inactive_ads"] == 1
        assert data["estimated_total_spend"] == 999.99
        assert data["actual_spend_available"] is True
        assert data["top_ads_count"] == 1
        assert data["top_ads"][0]["ad_id"] == "a"

    @pytest.mark.asyncio
    async def test_refresh_all_brand_summaries_includes_non_lending_brands(self):
        """Verify that refresh_all_brand_summaries pulls dynamic brands from staging, e.g. Kalyan Jewellers."""
        non_lending_brand = "Kalyan Jewellers"
        # Seed an ad for a brand NOT in LENDING_BRANDS
        session = FakeSession([
            FakeAd("kj1", non_lending_brand, is_active=True, end_date=None)
        ])
        
        # Run refresh_all without explicit brand list
        summaries = await IntelligenceService.refresh_all_brand_summaries(session)
        
        # Verify it was processed and returned
        found = next((s for s in summaries if s.get("brand") == non_lending_brand), None)
        assert found is not None
        assert found["active_ads"] == 1
        
        # Verify it was saved to DB
        assert non_lending_brand.lower() in session.summary_rows
        assert session.summary_rows[non_lending_brand.lower()].active_ads == 1

