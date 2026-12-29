"""Campaign service: CRUD, idempotent brand adds, stats, run registry.

Phase 1 runs campaigns in-process with asyncio tasks (no Redis/Celery
yet). ``_running_tasks`` prevents double-starting the same campaign in
this process; multi-process workers are a later phase that reuses the
same job state machine.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Ad, Brand, Campaign, CampaignStatus, JobStatus, ScrapeJob
from app.schemas.brand import BrandIn
from app.schemas.campaign import CampaignCreate, CampaignStats
from app.services import job_service

logger = logging.getLogger(__name__)

_running_tasks: dict[int, asyncio.Task] = {}


# ---------------------------------------------------------------------------
# Campaign CRUD
# ---------------------------------------------------------------------------
async def create_campaign(session: AsyncSession, data: CampaignCreate) -> Campaign:
    campaign = Campaign(
        name=data.name,
        country=data.country,
        budget_usd=data.budget_usd,
        status=CampaignStatus.PENDING.value,
    )
    session.add(campaign)
    await session.commit()
    await session.refresh(campaign)
    logger.info("Created campaign %d (%s)", campaign.id, campaign.name)
    return campaign


async def get_campaign(session: AsyncSession, campaign_id: int) -> Campaign | None:
    return await session.get(Campaign, campaign_id)


async def add_brands(
    session: AsyncSession,
    campaign_id: int,
    brands: list[BrandIn],
) -> tuple[int, int]:
    """Idempotently add brands to a campaign and create scrape jobs.

    Brands are upserted by ``page_id`` when provided, otherwise matched
    by (name, country). Returns (brands_added, jobs_created). Existing
    brand/job rows are never duplicated.
    """
    campaign = await session.get(Campaign, campaign_id)
    if campaign is None:
        raise ValueError(f"Campaign {campaign_id} does not exist")

    brand_ids: list[int] = []
    for brand_in in brands:
        brand_id = await _upsert_brand(session, brand_in, default_country=campaign.country)
        brand_ids.append(brand_id)
    await session.commit()

    jobs_created = await job_service.create_jobs(session, campaign_id, brand_ids)
    return len(brand_ids), jobs_created


async def _upsert_brand(
    session: AsyncSession, brand_in: BrandIn, default_country: str | None
) -> int:
    """Insert or return the id of an existing brand.

    Resolution order:
    1. If page_id is given, find existing brand with that page_id.
    2. If multiple brands share the same page_id, return the first one
       (aliases are allowed — the same Meta page can be referenced by
       different user-entered brand names).
    3. Otherwise, match by (name, country).
    """
    if brand_in.page_id:
        existing = await session.execute(
            select(Brand).where(Brand.page_id == str(brand_in.page_id))
        )
        brand = existing.scalars().first()
        if brand is not None:
            # Update name if it was previously unknown
            if brand.name != brand_in.name:
                logger.debug(
                    "Brand page_id %s already exists as '%s', reusing for '%s'",
                    brand_in.page_id, brand.name, brand_in.name,
                )
            return brand.id
        brand = Brand(
            name=brand_in.name,
            page_id=str(brand_in.page_id),
            country=brand_in.country or default_country,
            category=brand_in.category,
        )
        session.add(brand)
        await session.flush()
        return brand.id

    existing = await session.execute(
        select(Brand).where(
            Brand.name == brand_in.name,
            (Brand.country.is_(None)) | (Brand.country == (brand_in.country or default_country)),
        )
    )
    brand = existing.scalars().first()
    if brand is not None:
        return brand.id
    brand = Brand(
        name=brand_in.name,
        country=brand_in.country or default_country,
        category=brand_in.category,
    )
    session.add(brand)
    await session.flush()
    return brand.id


# ---------------------------------------------------------------------------
# Stats
# ---------------------------------------------------------------------------
async def get_campaign_stats(session: AsyncSession, campaign_id: int) -> CampaignStats:
    counts: dict[str, int] = {}
    for status in JobStatus:
        result = await session.execute(
            select(func.count())
            .select_from(ScrapeJob)
            .where(
                ScrapeJob.campaign_id == campaign_id,
                ScrapeJob.status == status.value,
            )
        )
        counts[status.value] = int(result.scalar_one())

    ads_result = await session.execute(
        select(func.count()).select_from(Ad).where(Ad.campaign_id == campaign_id)
    )
    ads_collected = int(ads_result.scalar_one())

    dur_result = await session.execute(
        select(func.avg(ScrapeJob.duration_ms)).where(
            ScrapeJob.campaign_id == campaign_id,
            ScrapeJob.duration_ms.is_not(None),
        )
    )
    avg_duration = dur_result.scalar_one()

    campaign = await session.get(Campaign, campaign_id)
    processed = counts[JobStatus.COMPLETED.value]
    total = sum(counts.values())
    success_rate = round(processed / total * 100, 2) if total else 0.0

    return CampaignStats(
        campaign_id=campaign_id,
        brands_total=total,
        brands_processed=processed,
        brands_pending=counts[JobStatus.PENDING.value] + counts[JobStatus.RUNNING.value],
        brands_failed=counts[JobStatus.FAILED.value],
        brands_dead=counts[JobStatus.DEAD.value],
        ads_collected=ads_collected,
        success_rate=success_rate,
        avg_job_duration_ms=int(avg_duration) if avg_duration is not None else None,
        status=campaign.status if campaign else "UNKNOWN",
    )


# ---------------------------------------------------------------------------
# Campaign run (in-process async task)
# ---------------------------------------------------------------------------
def is_running(campaign_id: int) -> bool:
    task = _running_tasks.get(campaign_id)
    return task is not None and not task.done()


def start_campaign_run(
    campaign_id: int,
    source,
    session_factory,
    settings,
    *,
    max_concurrency: int | None = None,
    stop_event: asyncio.Event | None = None,
) -> asyncio.Task:
    """Start a campaign in a background task. Returns the task; raises
    RuntimeError if the campaign is already running in this process."""
    if is_running(campaign_id):
        raise RuntimeError(f"Campaign {campaign_id} is already running")

    from app.services.scrape_runner import ScrapeRunner

    runner = ScrapeRunner(
        source,
        session_factory,
        settings=settings,
        max_concurrency=max_concurrency,
    )

    async def _run() -> dict[str, Any]:
        try:
            return await runner.run_campaign(campaign_id, stop_event=stop_event)
        finally:
            _running_tasks.pop(campaign_id, None)

    task = asyncio.create_task(_run())
    _running_tasks[campaign_id] = task
    return task


def cancel_campaign_run(campaign_id: int) -> bool:
    task = _running_tasks.get(campaign_id)
    if task is None or task.done():
        return False
    task.cancel()
    return True