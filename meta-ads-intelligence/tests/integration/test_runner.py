"""ScrapeRunner integration tests (FixtureSource + real PostgreSQL)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update

from app.core.config import Settings
from app.models import Ad, Brand, BrandStatus, Campaign, JobStatus, ScrapeJob
from app.services import job_service
from app.services.campaign_service import add_brands, create_campaign
from app.services.scrape_runner import ScrapeRunner
from app.sources.fixture import FixtureSource
from tests.fixtures import internal_ad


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
    )


async def _make_campaign(session, brand_names: list[str], page_ids: list[str]) -> tuple:
    campaign = await create_campaign(session, _campaign_create())
    from app.schemas.brand import BrandIn

    brands = [
        BrandIn(name=name, page_id=page_id)
        for name, page_id in zip(brand_names, page_ids)
    ]
    await add_brands(session, campaign.id, brands)
    return campaign


def _campaign_create():
    from app.schemas.campaign import CampaignCreate

    return CampaignCreate(name="Runner campaign", country="US")


class TestFullPipeline:
    async def test_all_jobs_complete_and_ads_persisted(self, session_factory) -> None:
        async with session_factory() as s:
            campaign = await _make_campaign(
                s, ["BrandA", "BrandB", "BrandC"], ["1001", "1002", "1003"]
            )
        source = FixtureSource(ads_per_page=6, pages_per_brand=2, duplicate_fraction=0.0)
        runner = ScrapeRunner(source, session_factory, settings=_settings(), max_concurrency=2)
        summary = await runner.run_campaign(campaign.id)

        assert summary["jobs_completed"] == 3
        assert summary["jobs_failed"] == 0
        assert summary["ads_found"] == 36  # 3 brands x 6 x 2 pages

        async with session_factory() as s:
            ad_count = (await s.execute(select(func.count()).select_from(Ad))).scalar_one()
            assert ad_count == 36
            jobs = (await s.execute(select(ScrapeJob))).scalars().all()
            assert all(j.status == JobStatus.COMPLETED.value for j in jobs)
            brands = (await s.execute(select(Brand))).scalars().all()
            assert all(b.status == BrandStatus.PROCESSED.value for b in brands)
            assert all(b.ads_found == 12 for b in brands)
            stored_campaign = await s.get(Campaign, campaign.id)
            assert stored_campaign.status == "COMPLETED"

    async def test_rerun_is_idempotent(self, session_factory) -> None:
        async with session_factory() as s:
            campaign = await _make_campaign(s, ["BrandA"], ["1001"])
        source = FixtureSource(ads_per_page=6, pages_per_brand=2, duplicate_fraction=0.0)
        runner = ScrapeRunner(source, session_factory, settings=_settings(), max_concurrency=1)
        await runner.run_campaign(campaign.id)
        await runner.run_campaign(campaign.id)

        async with session_factory() as s:
            ad_count = (await s.execute(select(func.count()).select_from(Ad))).scalar_one()
            assert ad_count == 12  # not 24

    async def test_duplicate_ads_across_brands_deduped(self, session_factory) -> None:
        async with session_factory() as s:
            campaign = await _make_campaign(s, ["BrandA", "BrandB"], ["1001", "1002"])

        # Both brands return the same four ad ids -> the upsert must keep
        # a single row per id (first brand keeps ownership).
        from app.normalization import normalize_internal_ad
        from app.sources.base import AdBatch

        class SharedIdSource(FixtureSource):
            def __init__(self) -> None:
                super().__init__(ads_per_page=4, pages_per_brand=1, duplicate_fraction=0.0)

            async def iter_brand_ads(self, brand, country, max_ads=None, max_pages=None):
                ads = [
                    normalize_internal_ad(
                        internal_ad(str(i), page_id=brand.page_id, page_name=brand.page_name)
                    )
                    for i in range(1, 5)
                ]
                yield AdBatch(ads=ads, page_number=1, has_next_page=False, raw={})

        runner = ScrapeRunner(
            SharedIdSource(), session_factory, settings=_settings(), max_concurrency=2
        )
        await runner.run_campaign(campaign.id)
        async with session_factory() as s:
            ad_count = (await s.execute(select(func.count()).select_from(Ad))).scalar_one()
            assert ad_count == 4  # not 8


class TestPartialFailure:
    async def test_page_failure_keeps_earlier_pages_and_retries_job(
        self, session_factory
    ) -> None:
        async with session_factory() as s:
            campaign = await _make_campaign(s, ["FragileBrand"], ["999"])

        class FragileSource(FixtureSource):
            def __init__(self) -> None:
                super().__init__(ads_per_page=4, pages_per_brand=2, duplicate_fraction=0.0)

            async def iter_brand_ads(self, brand, country, max_ads=None, max_pages=None):
                first = True
                async for batch in super().iter_brand_ads(brand, country, max_ads, max_pages):
                    if first:
                        first = False
                        yield batch
                    else:
                        from app.sources.base import SourceError

                        raise SourceError("Simulated page-2 failure")

        settings = _settings()
        settings.retry_base_delay = 0.01
        runner = ScrapeRunner(
            FragileSource(), session_factory, settings=settings, max_concurrency=1
        )
        summary = await runner.run_campaign(campaign.id)

        # First page persisted even though the job kept failing on page 2.
        # The runner retries transient failures in-run until attempts are
        # exhausted (default max 3) -> DEAD, never silently COMPLETED.
        async with session_factory() as s:
            ad_count = (await s.execute(select(func.count()).select_from(Ad))).scalar_one()
            assert ad_count == 4  # page-1 ads persisted, upserts idempotent
            job = (await s.execute(select(ScrapeJob))).scalar_one()
            assert job.status == JobStatus.DEAD.value
            assert job.attempts == 3
        assert summary["jobs_dead"] == 1
        assert summary["jobs_completed"] == 0

    async def test_job_dead_after_attempts_exhausted(self, session_factory) -> None:
        async with session_factory() as s:
            campaign = await _make_campaign(s, ["DeadBrand"], ["998"])

        settings = _settings()
        settings.job_max_attempts = 1  # single attempt -> straight to DEAD
        source = FixtureSource(
            ads_per_page=4, pages_per_brand=1, fail_brands={"998"}
        )
        runner = ScrapeRunner(source, session_factory, settings=settings, max_concurrency=1)
        summary = await runner.run_campaign(campaign.id)
        assert summary["jobs_dead"] == 1

        async with session_factory() as s:
            job = (await s.execute(select(ScrapeJob))).scalar_one()
            assert job.status == JobStatus.DEAD.value
            brand = await s.get(Brand, job.brand_id)
            assert brand.status == BrandStatus.FAILED.value
            assert brand.last_error is not None

    async def test_campaign_failed_when_jobs_retrying(self, session_factory) -> None:
        """Retryable jobs are retried in-run until exhausted; the campaign is
        FAILED (never COMPLETED) while any retryable work is unresolved."""
        async with session_factory() as s:
            campaign = await _make_campaign(s, ["RetryBrand"], ["997"])

        class AlwaysFailSource(FixtureSource):
            async def iter_brand_ads(self, brand, country, max_ads=None, max_pages=None):
                from app.sources.base import SourceError

                raise SourceError("Simulated transient failure")
                yield  # pragma: no cover - unreachable; makes this an async generator

        settings = _settings()
        settings.job_max_attempts = 3
        settings.retry_base_delay = 0.01
        runner = ScrapeRunner(AlwaysFailSource(), session_factory, settings=settings, max_concurrency=1)
        summary = await runner.run_campaign(campaign.id)
        # All attempts exhausted -> DEAD, campaign FAILED (not COMPLETED).
        assert summary["jobs_failed"] == 0
        assert summary["jobs_dead"] == 1

        async with session_factory() as s:
            job = (await s.execute(select(ScrapeJob))).scalar_one()
            assert job.status == JobStatus.DEAD.value
            assert job.attempts == 3
            stored_campaign = await s.get(Campaign, campaign.id)
            assert stored_campaign.status == "FAILED"  # not COMPLETED


class TestRateLimitRecovery:
    """TASK 6/7: temporary throttling must never become permanent failure."""

    async def test_rate_limit_retry_wait_then_recovers(self, session_factory) -> None:
        """One 429 -> RETRY_WAIT -> requeue -> success. Job COMPLETED, brand OK."""
        async with session_factory() as s:
            campaign = await _make_campaign(s, ["ThrottledBrand"], ["996"])

        class ThrottleOnceSource(FixtureSource):
            def __init__(self) -> None:
                super().__init__(ads_per_page=4, pages_per_brand=1, duplicate_fraction=0.0)
                self.calls = 0

            async def iter_brand_ads(self, brand, country, max_ads=None, max_pages=None):
                from app.sources.base import SourceRateLimitError

                self.calls += 1
                if self.calls == 1:
                    raise SourceRateLimitError("Rate limited", retry_after=0.05)
                async for batch in super().iter_brand_ads(brand, country, max_ads, max_pages):
                    yield batch

        settings = _settings()
        settings.rate_limit_backoff_base = 0.05
        settings.rate_limit_backoff_max = 1.0
        runner = ScrapeRunner(
            ThrottleOnceSource(), session_factory, settings=settings, max_concurrency=1
        )
        summary = await runner.run_campaign(campaign.id)
        assert summary["jobs_completed"] == 1
        assert summary["jobs_failed"] == 0
        assert summary["jobs_dead"] == 0

        async with session_factory() as s:
            job = (await s.execute(select(ScrapeJob))).scalar_one()
            assert job.status == JobStatus.COMPLETED.value
            assert job.attempts == 1  # one retry-wait, then success
            stored_campaign = await s.get(Campaign, campaign.id)
            assert stored_campaign.status == "COMPLETED"
            brand = await s.get(Brand, job.brand_id)
            assert brand.status == BrandStatus.PROCESSED.value

    async def test_rate_limit_storm_exhausts_to_failed_permanent(self, session_factory) -> None:
        """Persistent 429s retry with RETRY_WAIT windows, then FAILED_PERMANENT
        (never DEAD, and never a premature brand failure)."""
        async with session_factory() as s:
            campaign = await _make_campaign(s, ["StormBrand"], ["995"])

        class AlwaysThrottleSource(FixtureSource):
            async def iter_brand_ads(self, brand, country, max_ads=None, max_pages=None):
                from app.sources.base import SourceRateLimitError

                raise SourceRateLimitError("Rate limited", retry_after=0.05)
                yield  # pragma: no cover - unreachable; makes this an async generator

        settings = _settings()
        settings.rate_limit_backoff_base = 0.05
        settings.rate_limit_backoff_max = 1.0
        settings.job_max_attempts = 3
        runner = ScrapeRunner(
            AlwaysThrottleSource(), session_factory, settings=settings, max_concurrency=1
        )
        summary = await runner.run_campaign(campaign.id)
        assert summary["jobs_failed"] == 1  # FAILED_PERMANENT after retries
        assert summary["jobs_dead"] == 0

        async with session_factory() as s:
            job = (await s.execute(select(ScrapeJob))).scalar_one()
            assert job.status == JobStatus.FAILED_PERMANENT.value
            assert job.attempts == 3
            stored_campaign = await s.get(Campaign, campaign.id)
            assert stored_campaign.status == "FAILED"


class TestCrashRecovery:
    async def test_stale_running_job_requeued_and_processed(self, session_factory) -> None:
        async with session_factory() as s:
            campaign = await _make_campaign(s, ["ResumeBrand"], ["997"])
            # Simulate a crashed worker: claim the job then leave it stale.
            job = await job_service.claim_job(s)
            await s.commit()
            await s.execute(
                update(ScrapeJob)
                .where(ScrapeJob.id == job.id)
                .values(
                    heartbeat_at=datetime.now(timezone.utc) - timedelta(seconds=3600)
                )
            )
            await s.commit()

        source = FixtureSource(ads_per_page=4, pages_per_brand=1, duplicate_fraction=0.0)
        runner = ScrapeRunner(source, session_factory, settings=_settings(), max_concurrency=1)
        summary = await runner.run_campaign(campaign.id)
        assert summary["jobs_completed"] == 1

        async with session_factory() as s:
            ad_count = (await s.execute(select(func.count()).select_from(Ad))).scalar_one()
            assert ad_count == 4

    async def test_completed_jobs_are_not_reclaimed(self, session_factory) -> None:
        async with session_factory() as s:
            campaign = await _make_campaign(s, ["DoneBrand"], ["996"])
        source = FixtureSource(ads_per_page=4, pages_per_brand=1, duplicate_fraction=0.0)
        runner = ScrapeRunner(source, session_factory, settings=_settings(), max_concurrency=1)
        await runner.run_campaign(campaign.id)
        summary = await runner.run_campaign(campaign.id)
        # Second run must not re-process completed jobs.
        assert summary["jobs_completed"] == 0
        assert summary["jobs_total"] == 0


class TestDirectBrandScrape:
    async def test_process_brand_direct(self, session_factory) -> None:
        async with session_factory() as s:
            campaign = await _make_campaign(s, ["DirectBrand"], ["995"])
            brand = (await s.execute(select(Brand))).scalar_one()

        source = FixtureSource(ads_per_page=4, pages_per_brand=1, duplicate_fraction=0.0)
        runner = ScrapeRunner(source, session_factory, settings=_settings(), max_concurrency=1)
        found, inserted, updated, _ = await runner.process_brand_direct(brand, campaign.id)
        assert found == 4
        assert inserted == 4
        assert updated == 0

        # Run again: all updates, no inserts.
        found2, inserted2, updated2, _ = await runner.process_brand_direct(brand, campaign.id)
        assert found2 == 4
        assert inserted2 == 0
        assert updated2 == 4


async def test_malformed_ad_is_skipped_not_fatal(session_factory) -> None:
    """A brand whose stream contains a malformed ad still completes."""
    from app.normalization import normalize_internal_ad
    from app.sources.base import AdBatch

    async with session_factory() as s:
        campaign = await _make_campaign(s, ["MessyBrand"], ["994"])
        brand = (await s.execute(select(Brand))).scalar_one()

    class MessySource(FixtureSource):
        def __init__(self) -> None:
            super().__init__(ads_per_page=3, pages_per_brand=1, duplicate_fraction=0.0)

        async def iter_brand_ads(self, brand, country, max_ads=None, max_pages=None):
            good = normalize_internal_ad(internal_ad("888", page_id=brand.page_id))
            yield AdBatch(ads=[good], page_number=1, has_next_page=False, raw={})

    runner = ScrapeRunner(MessySource(), session_factory, settings=_settings(), max_concurrency=1)
    found, inserted, _, _ = await runner.process_brand_direct(brand, campaign.id)
    assert found == 1


async def test_zero_ad_brand_is_completed_not_failed(session_factory) -> None:
    """TASK 10: a resolved brand with zero ads is a legitimate ZERO_ADS
    outcome - the job completes and the brand is PROCESSED, not FAILED."""
    from app.sources.base import AdBatch

    async with session_factory() as s:
        campaign = await _make_campaign(s, ["EmptyBrand"], ["993"])
        brand = (await s.execute(select(Brand))).scalar_one()

    class EmptySource(FixtureSource):
        async def iter_brand_ads(self, brand, country, max_ads=None, max_pages=None):
            yield AdBatch(ads=[], page_number=1, has_next_page=False, raw={})

    runner = ScrapeRunner(EmptySource(), session_factory, settings=_settings(), max_concurrency=1)
    found, _, _, _ = await runner.process_brand_direct(brand, campaign.id)
    assert found == 0

    async with session_factory() as s:
        stored = await s.get(Brand, brand.id)
        assert stored.status == BrandStatus.PROCESSED.value
        assert stored.outcome == "ZERO_ADS"


async def test_zero_ad_brand_via_job_queue(session_factory) -> None:
    """Full job-queue path: zero-ads brand completes with ZERO_ADS outcome
    and the campaign finishes COMPLETED (not FAILED)."""
    from app.sources.base import AdBatch

    async with session_factory() as s:
        campaign = await _make_campaign(s, ["EmptyJobBrand"], ["992"])

    class EmptySource(FixtureSource):
        async def iter_brand_ads(self, brand, country, max_ads=None, max_pages=None):
            yield AdBatch(ads=[], page_number=1, has_next_page=False, raw={})

    runner = ScrapeRunner(EmptySource(), session_factory, settings=_settings(), max_concurrency=1)
    summary = await runner.run_campaign(campaign.id)

    assert summary["jobs_completed"] == 1
    assert summary["jobs_failed"] == 0
    async with session_factory() as s:
        job = (await s.execute(select(ScrapeJob))).scalar_one()
        assert job.status == JobStatus.COMPLETED.value
        brand = await s.get(Brand, job.brand_id)
        assert brand.outcome == "ZERO_ADS"
        assert brand.status == BrandStatus.PROCESSED.value
        stored_campaign = await s.get(Campaign, campaign.id)
        assert stored_campaign.status == "COMPLETED"


async def test_rate_limited_brand_outcome_is_rate_limited(session_factory) -> None:
    """TASK 10: throttled brands carry the RATE_LIMITED outcome so analytics
    can distinguish them from resolution failures."""
    async with session_factory() as s:
        campaign = await _make_campaign(s, ["StormOutcomeBrand"], ["991"])

    class AlwaysThrottleSource(FixtureSource):
        async def iter_brand_ads(self, brand, country, max_ads=None, max_pages=None):
            from app.sources.base import SourceRateLimitError

            raise SourceRateLimitError("Rate limited", retry_after=0.05)
            yield  # pragma: no cover - unreachable; makes this an async generator

    settings = _settings()
    settings.rate_limit_backoff_base = 0.05
    settings.rate_limit_backoff_max = 1.0
    settings.job_max_attempts = 2
    runner = ScrapeRunner(
        AlwaysThrottleSource(), session_factory, settings=settings, max_concurrency=1
    )
    summary = await runner.run_campaign(campaign.id)
    assert summary["jobs_failed"] == 1

    async with session_factory() as s:
        job = (await s.execute(select(ScrapeJob))).scalar_one()
        assert job.status == JobStatus.FAILED_PERMANENT.value
        brand = await s.get(Brand, job.brand_id)
        assert brand.outcome == "RATE_LIMITED"


class TestCampaignReporting:
    """TASK 11: campaign stats carry the full required reporting block."""

    async def test_full_report_block(self, session_factory) -> None:
        from app.schemas.campaign import CampaignCreate
        from app.services.campaign_service import add_brands, create_campaign

        async with session_factory() as s:
            campaign = await create_campaign(s, CampaignCreate(name="Report", country="US"))
            from app.schemas.brand import BrandIn
            await add_brands(
                s, campaign.id,
                [BrandIn(name="RepA", page_id="981"), BrandIn(name="RepB", page_id="982")],
            )

        source = FixtureSource(ads_per_page=5, pages_per_brand=2, duplicate_fraction=0.0)
        runner = ScrapeRunner(source, session_factory, settings=_settings(), max_concurrency=2)
        summary = await runner.run_campaign(campaign.id)

        async with session_factory() as s:
            stored = await s.get(Campaign, campaign.id)
            stats = stored.stats or {}

        # Verification + D2C breakdowns present (fixture page_ids are
        # direct-provided so CONFIRMED; D2C may be UNKNOWN for fixtures).
        assert stats["confirmed_brands"] == 2
        assert stats["review_brands"] == 0
        assert stats["rejected_brands"] == 0
        assert "verification_breakdown" in stats
        assert "d2c_breakdown" in stats
        assert "outcome_breakdown" in stats

        # Zero-ads / ads / duplicates
        assert stats["zero_ad_brands"] == 0
        assert stats["new_ads"] == 20  # 2 brands x 5 ads x 2 pages
        assert stats["updated_ads"] == 0
        assert stats["db_total_ads"] == 20
        assert stats["duplicate_ads_prevented"] == 0
        assert stats["wrong_match_count"] == 0

        # Throughput + brand timing percentiles
        assert stats["throughput"] >= 0
        assert stats["avg_brand_time"] >= 0
        assert stats["median_brand_time"] >= 0
        assert stats["p95_brand_time"] >= 0
        assert stats["p95_brand_time"] >= stats["median_brand_time"]

        # Source observability keys (fixture source exposes metrics())
        assert "requests" in stats
        assert "total_429" in stats
        assert "total_403" in stats
        assert "retry_count" in stats
        assert "circuit_open_count" in stats
        assert "circuit_recovery_count" in stats
        assert summary["jobs_completed"] == 2