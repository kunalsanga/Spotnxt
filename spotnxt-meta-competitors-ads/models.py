import uuid
from datetime import datetime
from sqlalchemy import (
    Column,
    String,
    Integer,
    Float,
    DateTime,
    Boolean,
    Text,
    ForeignKey,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.sql import func
from pgvector.sqlalchemy import Vector

from db import Base


class CompetitorAdStaging(Base):
    """
    Section 1: Raw Ad-Level Fields (Staging Table)
    Stores normalized raw competitor ad records from Playwright scraper.
    Extended with intelligence fields for duration, creative reuse, targeting, spend, and signal scoring.
    """
    __tablename__ = "competitor_ads_staging"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    ad_id = Column(Text, unique=True, index=True, nullable=False)
    competitor_id = Column(Text, index=True, nullable=False)
    niche = Column(Text, index=True, nullable=False)

    # --- Page / Brand Resolution ---
    page_id = Column(Text, nullable=True, index=True)
    page_name = Column(Text, nullable=True)
    ad_library_url = Column(Text, nullable=True)

    # --- Ad Copy / Creative ---
    creative_asset_reference = Column(Text, nullable=True)
    extracted_frames = Column(JSONB, nullable=True)
    transcript_text = Column(Text, nullable=True)
    ad_copy_text = Column(Text, nullable=True)
    headline = Column(Text, nullable=True)
    description = Column(Text, nullable=True)
    cta_type = Column(Text, nullable=True)
    format = Column(Text, default="image")
    placement = Column(Text, nullable=True)
    destination_type = Column(Text, nullable=True)
    landing_url = Column(Text, nullable=True)
    geo_region = Column(Text, default="ALL")

    # --- Media URLs ---
    image_url = Column(Text, nullable=True)
    video_url = Column(Text, nullable=True)
    thumbnail_url = Column(Text, nullable=True)
    media_type = Column(Text, nullable=True)  # image | video
    media_hash = Column(Text, nullable=True, index=True)
    media_status = Column(Text, default="pending")  # pending | downloaded | failed | skipped

    # --- Duration / Activity ---
    start_date = Column(DateTime(timezone=True), nullable=True)
    end_date = Column(DateTime(timezone=True), nullable=True)
    first_seen = Column(DateTime(timezone=True), nullable=True)
    last_seen = Column(DateTime(timezone=True), server_default=func.now())
    days_active = Column(Integer, default=1)
    days_running = Column(Integer, nullable=True)
    is_active = Column(Boolean, default=True, index=True)
    data_freshness_timestamp = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    # --- Platform Signal ---
    platforms = Column(JSONB, nullable=True)  # ["Facebook", "Instagram"]
    platform_count = Column(Integer, default=0)

    # --- Targeting (from Meta Ad Library transparency) ---
    countries = Column(JSONB, nullable=True)  # ["IN"]
    age_min = Column(Integer, nullable=True)
    age_max = Column(Integer, nullable=True)
    gender = Column(Text, nullable=True)  # all | men | women | null if unavailable

    # --- Creative Reuse ---
    creative_id = Column(Text, nullable=True, index=True)
    creative_reuse_count = Column(Integer, default=1)

    # --- Advertiser Scale ---
    advertiser_active_ad_count = Column(Integer, default=0)

    # --- Spend / Reach ---
    actual_spend = Column(Text, nullable=True)  # Meta-reported range string like "₹1.00 - ₹10,000.00"
    actual_reach = Column(Text, nullable=True)
    actual_impressions = Column(Text, nullable=True)
    estimated_spend = Column(Float, nullable=True)
    estimated_reach = Column(Float, nullable=True)
    estimation_method = Column(Text, nullable=True)
    estimation_inputs = Column(JSONB, nullable=True)

    # --- High-Signal Scoring ---
    high_signal_score = Column(Integer, nullable=True)  # 0-100
    high_signal_creative = Column(Boolean, default=False)
    signal_reasons = Column(JSONB, nullable=True)  # ["running 91 days", "creative reused 17 times", ...]

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class CompetitorRAGVector(Base):
    """
    Section 2 & Step 5: Vector Index Table
    Stores qualifying winning ads tagged with structural fixed-enum categories
    and 1536-dim embeddings generated from structural summary text.
    """
    __tablename__ = "competitor_rag_vectors"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    ad_id = Column(Text, ForeignKey("competitor_ads_staging.ad_id"), unique=True, nullable=False, index=True)
    competitor_id = Column(Text, index=True, nullable=False)
    niche = Column(Text, index=True, nullable=False)

    # Section 2 Tagged/Derived Fields (Fixed Enums)
    hook_type = Column(Text, nullable=False, index=True)
    emotional_angle = Column(Text, nullable=False)
    offer_structure = Column(Text, nullable=False)
    visual_style = Column(Text, nullable=False)
    pacing_structure = Column(Text, nullable=True)
    copy_tone = Column(Text, nullable=True)
    funnel_stage_inference = Column(Text, nullable=False, index=True)  # TOF | MOF | BOF
    destination_type = Column(Text, nullable=True, index=True)
    longevity_tier = Column(Text, nullable=False, index=True)  # short_lived_test | validated | evergreen

    # Structural Embedding Field
    structural_summary_text = Column(Text, nullable=False)
    embedding = Column(Vector(1536), nullable=False)

    is_active = Column(Boolean, default=True, index=True)
    staleness_weight = Column(Float, default=1.0)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class CompetitorAggregateRollup(Base):
    """
    Section 3 & Step 6: Competitor-Level Aggregate Fields
    Rolled up across all tracked ads for a competitor — used for benchmarking and trends.
    """
    __tablename__ = "competitor_aggregate_rollups"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    competitor_id = Column(Text, index=True, nullable=False)
    niche = Column(Text, index=True, nullable=False)

    total_active_ads = Column(Integer, default=0)
    ad_volume_trend = Column(Text, default="stable")  # rising | stable | falling
    pattern_frequency = Column(JSONB, nullable=True)  # % breakdown of tag combinations
    refresh_cadence_days = Column(Float, default=7.0) # average creative rotation cadence
    spend_tier_estimate = Column(Text, nullable=True)
    engagement_signals = Column(JSONB, nullable=True)
    page_metadata = Column(JSONB, nullable=True)
    longevity_distribution = Column(JSONB, nullable=True)  # % short-lived vs validated vs evergreen

    last_calculated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class CompetitorRefreshConfig(Base):
    """
    Section 9: Refresh Cadence Configurations
    Tracks refresh frequency and scheduled execution per competitor.
    """
    __tablename__ = "competitor_refresh_configs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    competitor_id = Column(Text, unique=True, index=True, nullable=False)
    priority_level = Column(Text, default="standard")  # high_priority_rival | standard | low_priority
    niche_type = Column(Text, default="dtc_ecommerce")  # dtc_ecommerce | b2b_high_ticket | local_services
    refresh_interval_days = Column(Integer, default=7)  # 3, 7, 14, 30

    last_refreshed_at = Column(DateTime(timezone=True), nullable=True)
    next_scheduled_refresh = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class CompetitorRollupSnapshot(Base):
    """
    Append-only historical snapshot log per competitor per refresh cycle.
    Enables real time-series computation of ad_volume_trend (rising/stable/falling)
    and measured creative refresh_cadence_days.
    """
    __tablename__ = "competitor_rollup_snapshots"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    competitor_id = Column(Text, index=True, nullable=False)
    niche = Column(Text, index=True, nullable=False)

    total_active_ads = Column(Integer, default=0)
    longevity_distribution = Column(JSONB, nullable=True)
    pattern_frequency = Column(JSONB, nullable=True)

    calculated_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)


class BrandResolution(Base):
    """
    Tracks brand-to-Meta-page resolution with validation.
    Prevents silent acceptance of wrong pages.
    """
    __tablename__ = "brand_resolutions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    requested_brand = Column(Text, index=True, nullable=False)
    resolved_page_name = Column(Text, nullable=True)
    resolved_page_id = Column(Text, nullable=True)
    resolved_page_url = Column(Text, nullable=True)
    resolution_confidence = Column(Float, default=0.0)  # 0.0 - 1.0
    resolution_reason = Column(Text, nullable=True)
    resolution_status = Column(Text, default="REVIEW")  # CONFIRMED | REVIEW | REJECTED
    niche = Column(Text, default="General")
    country_code = Column(Text, default="ALL")
    known_page_id = Column(Text, nullable=True)  # Pre-cached page ID if available

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class CreativeReuse(Base):
    """
    Tracks creative identity and reuse counts across ads.
    """
    __tablename__ = "creative_reuse"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    creative_id = Column(Text, unique=True, index=True, nullable=False)
    competitor_id = Column(Text, index=True, nullable=False)
    media_url = Column(Text, nullable=True)
    media_hash = Column(Text, nullable=True, index=True)
    media_type = Column(Text, nullable=True)
    reuse_count = Column(Integer, default=1)
    ad_ids = Column(JSONB, nullable=True)  # ["ad_1", "ad_2"]
    first_seen = Column(DateTime(timezone=True), nullable=True)
    last_seen = Column(DateTime(timezone=True), nullable=True)
    is_high_signal = Column(Boolean, default=False)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class BrandIntelligence(Base):
    """
    Brand-Level Intelligence Summary (one row per brand, idempotently refreshed).

    Aggregated from competitor_ads_staging after collection:
    - total_collected_ads / active_ads / inactive_ads: ad counts.
      active_ads = ads the source confirms are CURRENTLY RUNNING (end-date aware).
    - estimated_total_spend: SUM of per-ad estimated_spend ONLY (estimates).
      Actual Meta-reported spend (actual_spend range strings) is tracked
      separately via actual_spend_ads_count / actual_spend_available and is
      NEVER merged into estimated figures.
    - top_ads: JSONB snapshot of top ads ranked by derived high_signal_score
      (duration, creative reuse, advertiser scale, platform breadth).
      These are NOT Meta-reported "top performing" ads.
    """
    __tablename__ = "brand_intelligence"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    brand = Column(Text, unique=True, index=True, nullable=False)  # canonical name e.g. 'InCred'
    niche = Column(Text, index=True, default="General")
    country_code = Column(Text, default="ALL")

    # --- Ad counts ---
    # total_collected_ads: every ad ever scraped/collected for the brand (all rows).
    # active_ads: ads the source confirms are CURRENTLY RUNNING — end-date/status aware,
    #   NOT just COUNT(*). If end_date has passed -> NOT active.
    # inactive_ads: collected but not currently running (inactive flag, expired end_date, or completed duration).
    total_collected_ads = Column(Integer, default=0)
    active_ads = Column(Integer, default=0)
    inactive_ads = Column(Integer, default=0)
    unique_creatives = Column(Integer, default=0)

    # --- Spend (estimated vs actual kept strictly separate) ---
    estimated_total_spend = Column(Float, nullable=True)
    estimated_spend_ads_counted = Column(Integer, default=0)
    actual_spend_ads_count = Column(Integer, default=0)
    actual_spend_available = Column(Boolean, default=False)

    # --- Duration stats (over active ads) ---
    avg_days_running = Column(Float, nullable=True)
    max_days_running = Column(Integer, nullable=True)

    # --- High-signal stats (over active ads) ---
    avg_high_signal_score = Column(Float, nullable=True)
    max_high_signal_score = Column(Integer, nullable=True)
    high_signal_ads_count = Column(Integer, default=0)

    # --- Top/high-signal ads snapshot ---
    top_ads_count = Column(Integer, default=0)
    top_ads = Column(JSONB, nullable=True)  # [{rank, ad_id, creative_id, headline, score, days_running, ...}]
    platforms = Column(JSONB, nullable=True)

    last_collection_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class LayaAdDecision(Base):
    """Latest structured Laya decision for each staged ad; one row per ad."""
    __tablename__ = "laya_ad_decisions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    ad_id = Column(Text, ForeignKey("competitor_ads_staging.ad_id", ondelete="CASCADE"), unique=True, nullable=False, index=True)
    brand = Column(Text, nullable=False, index=True)
    priority = Column(Text, nullable=False)
    investigate = Column(Boolean, nullable=False)
    creative_strategy = Column(Text, nullable=False)
    decision_score = Column(Float, nullable=True)
    confidence = Column(Float, nullable=True)
    model = Column(Text, nullable=True)
    latency_ms = Column(Integer, nullable=True)
    gpt_rag_eligible = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
