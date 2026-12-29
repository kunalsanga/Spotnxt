"""ScrapeRunner + background media pipeline integration tests (TASK 9).

Verifies that when a MediaIngestionService is attached to the runner:

- brand jobs complete and ads are stored normally,
- completed brands with ads are enqueued for media download,
- media downloads run through their OWN rate limiter (isolated from any
  Meta API request budget),
- the campaign summary carries media metrics (total/success/failed),
- MediaAsset rows are persisted with COMPLETED status.
"""
from __future__ import annotations

from sqlalchemy import func, select

from app.core.config import Settings
from app.models import Ad, Brand, MediaAsset, MediaStatus
from app.services.campaign_service import add_brands, create_campaign
from app.services.media_ingestion import MediaIngestionService, build_media_pipeline
from app.services.scrape_runner import ScrapeRunner
from app.sources.fixture import FixtureSource


def _settings() -> Settings:
    return Settings(
        database_url="postgresql+asyncpg://unused:unused@localhost/unused",
        requests_per_second=10000.0,
        max_retries=2,
        retry_base_delay=0.01,
        retry_max_delay=0.05,
        job_timeout=120,
        job_heartbeat_interval=1,
        job_stale_seconds=300,
        page_size=10,
        media_max_concurrency=4,
        media_requests_per_second=10000.0,
    )


async def _make_campaign(session, brand_names, page_ids):
    from app.schemas.brand import BrandIn
    from app.schemas.campaign import CampaignCreate

    campaign = await create_campaign(session, CampaignCreate(name="Media runner", country="US"))
    brands = [
        BrandIn(name=name, page_id=page_id)
        for name, page_id in zip(brand_names, page_ids)
    ]
    await add_brands(session, campaign.id, brands)
    return campaign


class TestBackgroundMedia:
    async def test_runner_downloads_media_in_background(self, session_factory, tmp_path) -> None:
        from app.core.config import get_settings

        async with session_factory() as s:
            campaign = await _make_campaign(s, ["BrandA", "BrandB"], ["1001", "1002"])

        settings = _settings()
        settings.media_storage_dir = str(tmp_path / "media")

        source = FixtureSource(ads_per_page=4, pages_per_brand=1, duplicate_fraction=0.0)
        # Fixture mode: mock transport serves a fake PNG for placeholder URLs.
        ingester = build_media_pipeline(
            session_factory, settings, transport=None, fixture_mode=True
        )
        runner = ScrapeRunner(
            source, session_factory, settings=settings,
            max_concurrency=2, media_ingester=ingester,
        )
        summary = await runner.run_campaign(campaign.id)

        # Collection itself is unaffected by the media pipeline.
        assert summary["jobs_completed"] == 2
        assert summary["ads_found"] == 8  # 2 brands x 4 ads

        # Media ran in the background and completed with the mock transport.
        assert summary.get("media_total", 0) >= 8  # >= 1 asset per ad
        assert summary["media_successful"] == summary["media_total"]
        assert summary["media_failed"] == 0

        # MediaAsset rows persisted as COMPLETED for the campaign's ads.
        async with session_factory() as s:
            ad_ids = list(
                (await s.execute(select(Ad.id).where(Ad.campaign_id == campaign.id))).scalars().all()
            )
            assert len(ad_ids) == 8
            asset_count = (
                await s.execute(
                    select(func.count())
                    .select_from(MediaAsset)
                    .where(MediaAsset.ad_id.in_(ad_ids))
                )
            ).scalar_one()
            assert asset_count == summary["media_total"]
            failed_assets = (
                await s.execute(
                    select(func.count())
                    .select_from(MediaAsset)
                    .where(
                        MediaAsset.ad_id.in_(ad_ids),
                        MediaAsset.download_status != MediaStatus.COMPLETED.value,
                    )
                )
            ).scalar_one()
            assert failed_assets == 0

    async def test_media_uses_isolated_rate_limiter(self, session_factory, tmp_path) -> None:
        async with session_factory() as s:
            campaign = await _make_campaign(s, ["BrandA"], ["1001"])

        settings = _settings()
        settings.media_storage_dir = str(tmp_path / "media")

        source = FixtureSource(ads_per_page=2, pages_per_brand=1, duplicate_fraction=0.0)
        ingester = build_media_pipeline(
            session_factory, settings, transport=None, fixture_mode=True
        )
        runner = ScrapeRunner(
            source, session_factory, settings=settings,
            max_concurrency=1, media_ingester=ingester,
        )

        # The media downloader owns its own rate limiter configured from the
        # media_* settings - it can never draw from the Meta API budget.
        downloader = ingester._downloader
        assert downloader._limiter is not None
        assert downloader._settings is settings
        assert downloader._max_retries == settings.media_max_retries
        assert downloader._request_timeout == settings.media_request_timeout
        assert downloader._settings.media_max_concurrency == settings.media_max_concurrency

        summary = await runner.run_campaign(campaign.id)
        assert summary["jobs_completed"] == 1
        assert summary["media_total"] > 0

    async def test_no_media_pipeline_by_default(self, session_factory) -> None:
        async with session_factory() as s:
            campaign = await _make_campaign(s, ["BrandA"], ["1001"])

        source = FixtureSource(ads_per_page=2, pages_per_brand=1, duplicate_fraction=0.0)
        runner = ScrapeRunner(source, session_factory, settings=_settings(), max_concurrency=1)
        summary = await runner.run_campaign(campaign.id)

        assert summary["jobs_completed"] == 1
        # No media keys when no ingester was attached.
        assert not any(k.startswith("media_") for k in summary)
        async with session_factory() as s:
            ad_ids = list(
                (await s.execute(select(Ad.id).where(Ad.campaign_id == campaign.id))).scalars().all()
            )
            asset_count = (
                await s.execute(
                    select(func.count())
                    .select_from(MediaAsset)
                    .where(MediaAsset.ad_id.in_(ad_ids))
                )
            ).scalar_one()
            assert asset_count == 0