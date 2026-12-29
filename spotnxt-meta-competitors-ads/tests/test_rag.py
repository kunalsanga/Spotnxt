"""
Unit and Integration Tests for Competitor Winning-Ad RAG Intelligence Layer.

Tests:
1. Relative Percentile Sampling Engine (Section 8)
2. Snapshot Ad Diffing Engine & Cadence Priority Overrides (Section 9)
3. Tagging & Structural Summary String Construction (Section 2 & Step 4)
4. Vector Embedding Generation (Step 5)
5. Aggregate Rollups Calculation & Dual Retrieval Engine (Step 6 & Step 7)
"""

import pytest
from datetime import datetime
from rag.sampling_engine import select_winning_ads_for_competitor, classify_longevity_tier
from rag.diffing_engine import diff_scraped_ads_against_db, compute_next_refresh_schedule
from rag.tagging_engine import build_structural_summary, heuristic_fallback_tagging
from rag.embeddings import generate_structural_embedding


def test_classify_longevity_tier():
    assert classify_longevity_tier(days_active=50, percentile_rank=0.85) == "evergreen"
    assert classify_longevity_tier(days_active=20, percentile_rank=0.60) == "validated"
    assert classify_longevity_tier(days_active=5, percentile_rank=0.20) == "short_lived_test"


def test_relative_percentile_sampling_population_floor_and_cap():
    # Generate 15 sample ads with varying active durations
    sample_ads = [
        {"ad_id": f"ad_{i}", "days_active": i * 5} for i in range(1, 16)
    ]

    winning, all_processed = select_winning_ads_for_competitor(
        sample_ads,
        top_percentile=0.25,
        min_ads_for_percentile=10,
        min_days_floor=14,
        min_observation_window=7,
        max_winning_ads_cap=20,
    )

    # 15 ads >= 10 min requirement -> top 25% selected (math.ceil(15 * 0.25) = 4)
    assert len(winning) == 4
    # Highest days_active (75) should be top candidate
    assert winning[0]["days_active"] == 75
    assert winning[0]["longevity_tier"] == "evergreen"


def test_relative_percentile_sampling_small_population_fallback():
    # 5 sample ads (< 10 min requirement) -> fallback to absolute floor days_active >= 14
    small_ads = [
        {"ad_id": "ad_1", "days_active": 30},
        {"ad_id": "ad_2", "days_active": 18},
        {"ad_id": "ad_3", "days_active": 10},
        {"ad_id": "ad_4", "days_active": 5},
    ]

    winning, _ = select_winning_ads_for_competitor(
        small_ads,
        top_percentile=0.25,
        min_ads_for_percentile=10,
        min_days_floor=14,
        min_observation_window=7,
    )

    # Only ad_1 (30 days) and ad_2 (18 days) meet days_active >= 14
    assert len(winning) == 2
    assert set(a["ad_id"] for a in winning) == {"ad_1", "ad_2"}


def test_ad_diffing_engine():
    existing_db = [
        {"ad_id": "ad_101", "is_active": True, "days_active": 10},
        {"ad_id": "ad_102", "is_active": True, "days_active": 5},
    ]

    scraped_latest = [
        {"ad_id": "ad_101", "days_active": 17},  # Still active
        {"ad_id": "ad_103", "days_active": 2},   # Brand new ad
    ]

    diff = diff_scraped_ads_against_db(scraped_latest, existing_db)

    assert len(diff["new_ads"]) == 1
    assert diff["new_ads"][0]["ad_id"] == "ad_103"

    assert len(diff["still_active_ads"]) == 1
    assert diff["still_active_ads"][0]["ad_id"] == "ad_101"

    assert len(diff["vanished_ads"]) == 1
    assert diff["vanished_ads"][0]["ad_id"] == "ad_102"
    assert diff["vanished_ads"][0]["is_active"] is False


def test_cadence_priority_schedule_overrides():
    days_high, _ = compute_next_refresh_schedule(priority_level="high_priority_rival")
    assert days_high == 3

    days_std, _ = compute_next_refresh_schedule(priority_level="standard", niche_type="dtc_ecommerce")
    assert days_std == 7

    days_b2b, _ = compute_next_refresh_schedule(priority_level="standard", niche_type="b2b_high_ticket")
    assert days_b2b == 14


def test_structural_summary_text_construction():
    tags = {
        "hook_type": "Problem-agitation",
        "emotional_angle": "urgency",
        "offer_structure": "limited_time",
        "visual_style": "UGC_talking_head",
    }
    summary = build_structural_summary(tags, destination_type="WhatsApp", longevity_tier="evergreen")
    assert "Problem-agitation hook" in summary
    assert "UGC_talking_head visual style" in summary
    assert "WhatsApp destination" in summary
    assert "evergreen tier" in summary


def test_embedding_vector_generation():
    text = "Problem-agitation hook, UGC visual style, urgency emotional angle with limited_time offer, WhatsApp destination, evergreen tier"
    embedding = generate_structural_embedding(text)

    assert isinstance(embedding, list)
    assert len(embedding) == 1536


@pytest.mark.asyncio
async def test_video_keyframe_and_transcript_tagging_pass():
    from rag.tagging_engine import tag_ad_structural_fields

    copy = "Stop wasting money on manual Meta Ads Manager setup! Learn how AI automates your campaign in 5 minutes."
    transcript = "Hey guys! If your ROAS is dropping, stop right here. Our AI system handles budget scaling automatically."
    frames = [
        "https://scontent.fbcdn.net/v/frame1.jpg",
        "https://scontent.fbcdn.net/v/frame2.jpg",
    ]

    tags, summary = await tag_ad_structural_fields(
        ad_copy=copy,
        cta_text="Sign Up",
        format_type="video",
        destination_type="Website",
        longevity_tier="evergreen",
        extracted_frames=frames,
        transcript_text=transcript,
    )

    assert isinstance(tags, dict)
    assert "hook_type" in tags
    assert "visual_style" in tags
    assert "evergreen tier" in summary


def test_competitor_rollup_snapshot_model():
    from models import CompetitorRollupSnapshot, CompetitorAggregateRollup

    snap = CompetitorRollupSnapshot(
        competitor_id="Madgicx",
        niche="General",
        total_active_ads=16,
        longevity_distribution={"evergreen_pct": 100.0, "validated_pct": 0.0, "short_lived_pct": 0.0},
    )
    assert snap.competitor_id == "Madgicx"
    assert snap.total_active_ads == 16
