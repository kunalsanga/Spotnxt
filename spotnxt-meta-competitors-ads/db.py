import sys
import logging
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import declarative_base
from config import settings

logger = logging.getLogger("rag_db")

_db_url = settings.COMPETITOR_DB_URL

if "postgresql://" in _db_url and "+asyncpg" not in _db_url and "+psycopg" not in _db_url:
    _db_url = _db_url.replace("postgresql://", "postgresql+psycopg_async://")

engine = create_async_engine(
    _db_url,
    echo=False,
    pool_pre_ping=True,
    pool_recycle=300,
    connect_args={
        "prepare_threshold": None
    }
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False
)

Base = declarative_base()


async def get_db():
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def init_db():
    """Initializes tables, new columns, and pgvector extension if not exists."""
    async with engine.begin() as conn:
        try:
            from sqlalchemy import text
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector;"))
            
            # Safe idempotent column migrations for updated schema fields
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS extracted_frames JSONB;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS transcript_text TEXT;"))
            await conn.execute(text("ALTER TABLE competitor_aggregate_rollups ADD COLUMN IF NOT EXISTS engagement_signals JSONB;"))
            await conn.execute(text("ALTER TABLE competitor_aggregate_rollups ADD COLUMN IF NOT EXISTS page_metadata JSONB;"))

            # Intelligence feature columns
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS page_id TEXT;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS page_name TEXT;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS ad_library_url TEXT;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS headline TEXT;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS description TEXT;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS landing_url TEXT;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS image_url TEXT;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS video_url TEXT;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS thumbnail_url TEXT;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS media_type TEXT;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS media_hash TEXT;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS media_status TEXT DEFAULT 'pending';"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS start_date TIMESTAMPTZ;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS end_date TIMESTAMPTZ;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS days_running INTEGER;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS platforms JSONB;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS platform_count INTEGER DEFAULT 0;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS countries JSONB;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS age_min INTEGER;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS age_max INTEGER;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS gender TEXT;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS creative_id TEXT;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS creative_reuse_count INTEGER DEFAULT 1;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS advertiser_active_ad_count INTEGER DEFAULT 0;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS actual_spend TEXT;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS actual_reach TEXT;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS actual_impressions TEXT;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS estimated_spend DOUBLE PRECISION;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS estimated_reach DOUBLE PRECISION;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS estimation_method TEXT;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS estimation_inputs JSONB;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS high_signal_score INTEGER;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS high_signal_creative BOOLEAN DEFAULT FALSE;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS signal_reasons JSONB;"))
            await conn.execute(text("ALTER TABLE competitor_ads_staging ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ DEFAULT NOW();"))

            # Brand resolution and creative reuse tables
            await conn.execute(text("""
                CREATE TABLE IF NOT EXISTS brand_resolutions (
                    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    requested_brand TEXT NOT NULL,
                    resolved_page_name TEXT,
                    resolved_page_id TEXT,
                    resolved_page_url TEXT,
                    resolution_confidence DOUBLE PRECISION DEFAULT 0.0,
                    resolution_reason TEXT,
                    resolution_status TEXT DEFAULT 'REVIEW',
                    niche TEXT DEFAULT 'General',
                    country_code TEXT DEFAULT 'ALL',
                    known_page_id TEXT,
                    created_at TIMESTAMPTZ DEFAULT NOW(),
                    updated_at TIMESTAMPTZ DEFAULT NOW()
                );
            """))
            await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_brand_resolutions_requested ON brand_resolutions(requested_brand);"))

            await conn.execute(text("""
                CREATE TABLE IF NOT EXISTS creative_reuse (
                    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    creative_id TEXT UNIQUE NOT NULL,
                    competitor_id TEXT NOT NULL,
                    media_url TEXT,
                    media_hash TEXT,
                    media_type TEXT,
                    reuse_count INTEGER DEFAULT 1,
                    ad_ids JSONB,
                    first_seen TIMESTAMPTZ,
                    last_seen TIMESTAMPTZ,
                    is_high_signal BOOLEAN DEFAULT FALSE,
                    created_at TIMESTAMPTZ DEFAULT NOW(),
                    updated_at TIMESTAMPTZ DEFAULT NOW()
                );
            """))
            await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_creative_reuse_competitor ON creative_reuse(competitor_id);"))
            await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_creative_reuse_media_hash ON creative_reuse(media_hash);"))

            # Brand-level intelligence summary table (one row per brand, refreshed in place)
            await conn.execute(text("""
                CREATE TABLE IF NOT EXISTS brand_intelligence (
                    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    brand TEXT UNIQUE NOT NULL,
                    niche TEXT DEFAULT 'General',
                    country_code TEXT DEFAULT 'ALL',
                    total_collected_ads INTEGER DEFAULT 0,
                    active_ads INTEGER DEFAULT 0,
                    inactive_ads INTEGER DEFAULT 0,
                    unique_creatives INTEGER DEFAULT 0,
                    estimated_total_spend DOUBLE PRECISION,
                    estimated_spend_ads_counted INTEGER DEFAULT 0,
                    actual_spend_ads_count INTEGER DEFAULT 0,
                    actual_spend_available BOOLEAN DEFAULT FALSE,
                    avg_days_running DOUBLE PRECISION,
                    max_days_running INTEGER,
                    avg_high_signal_score DOUBLE PRECISION,
                    max_high_signal_score INTEGER,
                    high_signal_ads_count INTEGER DEFAULT 0,
                    top_ads_count INTEGER DEFAULT 0,
                    top_ads JSONB,
                    platforms JSONB,
                    last_collection_at TIMESTAMPTZ,
                    created_at TIMESTAMPTZ DEFAULT NOW(),
                    updated_at TIMESTAMPTZ DEFAULT NOW()
                );
            """))
            await conn.execute(text("CREATE INDEX IF NOT EXISTS idx_brand_intelligence_brand ON brand_intelligence(brand);"))

            # Idempotent migration: pre-existing brand_intelligence tables used
            # total_ads; renamed to total_collected_ads when the active/inactive
            # distinction was introduced.
            await conn.execute(text("""
                DO $$
                BEGIN
                    IF EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'brand_intelligence' AND column_name = 'total_ads'
                    ) AND NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_name = 'brand_intelligence' AND column_name = 'total_collected_ads'
                    ) THEN
                        ALTER TABLE brand_intelligence RENAME COLUMN total_ads TO total_collected_ads;
                    END IF;
                END $$;
            """))
            await conn.execute(text("ALTER TABLE brand_intelligence ADD COLUMN IF NOT EXISTS inactive_ads INTEGER DEFAULT 0;"))

            # Optional AI decision layer; latest decision is upserted per ad.
            await conn.execute(text("""
                CREATE TABLE IF NOT EXISTS laya_ad_decisions (
                    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                    ad_id TEXT UNIQUE NOT NULL REFERENCES competitor_ads_staging(ad_id) ON DELETE CASCADE,
                    brand TEXT NOT NULL,
                    priority TEXT NOT NULL CHECK (priority IN ('low', 'medium', 'high')),
                    investigate BOOLEAN NOT NULL,
                    creative_strategy TEXT NOT NULL,
                    decision_score DOUBLE PRECISION,
                    confidence DOUBLE PRECISION,
                    model TEXT,
                    latency_ms INTEGER,
                    gpt_rag_eligible BOOLEAN NOT NULL DEFAULT FALSE,
                    created_at TIMESTAMPTZ DEFAULT NOW(),
                    updated_at TIMESTAMPTZ DEFAULT NOW()
                );
                CREATE INDEX IF NOT EXISTS idx_laya_decisions_brand ON laya_ad_decisions(brand);
            """))

            await conn.run_sync(Base.metadata.create_all)
            logger.info("✅ Database tables, missing columns, and pgvector extension initialized successfully.")
        except Exception as e:
            logger.error(f"❌ Failed to initialize database: {e}")
