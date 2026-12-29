"""Persistence integration tests: idempotency and constraints."""
from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.models import Ad, Brand, JobStatus, ScrapeJob
from app.normalization import normalize_internal_ad
from app.services import job_service
from app.services.ads import upsert_ads
from app.services.campaign_service import add_brands, create_campaign
from tests.fixtures import internal_ad


async def _normalized(ad_id: str, page_id: str = "100000000000001") -> list:
    return [normalize_internal_ad(internal_ad(ad_id, page_id=page_id, page_name="Acme"))]


class TestAdUpsertIdempotency:
    async def test_second_run_does_not_duplicate(self, session) -> None:
        # Create the owning brand first (FK).
        brand = Brand(name="Acme", page_id="100000000000001")
        session.add(brand)
        await session.flush()

        inserted, updated = await upsert_ads(
            session, brand_id=brand.id, campaign_id=None, ads=await _normalized("111")
        )
        await session.commit()
        assert inserted == 1 and updated == 0

        inserted2, updated2 = await upsert_ads(
            session, brand_id=brand.id, campaign_id=None, ads=await _normalized("111")
        )
        await session.commit()
        assert inserted2 == 0 and updated2 == 1

        count = (await session.execute(select(func.count()).select_from(Ad))).scalar_one()
        assert count == 1

    async def test_upsert_updates_content_and_preserves_first_seen(self, session) -> None:
        brand = Brand(name="Acme", page_id="1")
        session.add(brand)
        await session.flush()

        await upsert_ads(session, brand_id=brand.id, campaign_id=None, ads=await _normalized("222"))
        await session.commit()
        first = (await session.execute(select(Ad))).scalar_one()

        changed = [normalize_internal_ad(internal_ad("222", page_name="Acme v2", body="new body"))]
        await upsert_ads(session, brand_id=brand.id, campaign_id=None, ads=changed)
        await session.commit()

        row = (await session.execute(select(Ad))).scalar_one()
        assert row.primary_text == "new body"
        assert row.page_name == "Acme v2"
        assert row.first_seen_at == first.first_seen_at

    async def test_same_ad_id_from_two_brands_single_row(self, session) -> None:
        b1 = Brand(name="Brand One", page_id="1")
        b2 = Brand(name="Brand Two", page_id="2")
        session.add_all([b1, b2])
        await session.flush()

        await upsert_ads(session, brand_id=b1.id, campaign_id=None, ads=await _normalized("333"))
        await session.commit()
        await upsert_ads(
            session,
            brand_id=b2.id,
            campaign_id=None,
            ads=await _normalized("333", page_id="2"),
        )
        await session.commit()

        count = (await session.execute(select(func.count()).select_from(Ad))).scalar_one()
        assert count == 1
        # Original brand keeps ownership.
        row = (await session.execute(select(Ad))).scalar_one()
        assert row.brand_id == b1.id


class TestUniqueConstraints:
    async def test_meta_ad_id_unique(self, session) -> None:
        b1 = Brand(name="A", page_id="1")
        b2 = Brand(name="B", page_id="2")
        session.add_all([b1, b2])
        await session.flush()

        from sqlalchemy.exc import IntegrityError

        await upsert_ads(session, brand_id=b1.id, campaign_id=None, ads=await _normalized("555"))
        await session.commit()
        # A plain INSERT (no conflict handling) must fail on the unique index.
        session.add(Ad(meta_ad_id="555", brand_id=b2.id))
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()

    async def test_brand_page_id_may_be_shared_by_aliases(self, session) -> None:
        """page_id is intentionally NON-unique: multiple brand aliases can
        legitimately resolve to the same Meta page (migration 001)."""
        session.add(Brand(name="Nike", page_id="777"))
        await session.commit()
        session.add(Brand(name="Nike Running", page_id="777"))
        await session.commit()
        rows = (
            await session.execute(select(Brand).where(Brand.page_id == "777"))
        ).scalars().all()
        assert len(rows) == 2

    async def test_scrape_job_unique_per_brand_campaign(self, session, session_factory) -> None:
        campaign = await create_campaign(session, _campaign())
        from app.schemas.brand import BrandIn

        brands_added, jobs1 = await add_brands(
            session, campaign.id, [BrandIn(name="Nike", page_id="100000000000001")]
        )
        # Adding the same brand again must not create a second job.
        brands_added2, jobs2 = await add_brands(
            session, campaign.id, [BrandIn(name="Nike", page_id="100000000000001")]
        )
        count = (
            await session.execute(select(func.count()).select_from(ScrapeJob))
        ).scalar_one()
        assert count == 1
        assert jobs1 == 1 and jobs2 == 0


class TestBrandUpsert:
    async def test_same_page_id_reuses_brand(self, session) -> None:
        campaign = await create_campaign(session, _campaign())
        from app.schemas.brand import BrandIn

        await add_brands(session, campaign.id, [BrandIn(name="Nike", page_id="88")])
        await add_brands(session, campaign.id, [BrandIn(name="Nike Inc", page_id="88")])
        count = (await session.execute(select(func.count()).select_from(Brand))).scalar_one()
        assert count == 1


async def test_job_status_transitions_db(engine, session, session_factory) -> None:
    """claim_job -> complete_job end to end against real SQL."""
    campaign = await create_campaign(session, _campaign())
    from app.schemas.brand import BrandIn

    await add_brands(session, campaign.id, [BrandIn(name="Adidas", page_id="55")])
    job_id = (await session.execute(select(ScrapeJob.id))).scalar_one()

    async with session_factory() as s:
        job = await job_service.claim_job(s)
        await s.commit()
        assert job is not None and job.status == JobStatus.RUNNING.value

    async with session_factory() as s:
        job = await s.get(ScrapeJob, job_id)
        await job_service.complete_job(s, job, ads_found=10, duration_ms=500)
        await s.commit()

    async with session_factory() as s:
        job = await s.get(ScrapeJob, job_id)
        assert job.status == JobStatus.COMPLETED.value
        assert job.ads_found == 10


def _campaign():
    from app.schemas.campaign import CampaignCreate

    return CampaignCreate(name="Integration campaign", country="US")