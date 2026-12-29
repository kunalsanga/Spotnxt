"""FastAPI routes.

    GET  /health                       - db + source liveness
    POST /campaigns                    - create a campaign
    GET  /api/campaigns                - list campaigns
    POST /campaigns/{id}/brands        - add brands (idempotent) + create jobs
    POST /campaigns/{id}/run           - start an in-process scrape run
    POST /campaigns/{id}/cancel        - request cancellation
    GET  /campaigns/{id}               - campaign detail
    GET  /campaigns/{id}/stats         - live progress numbers
    GET  /campaigns/{id}/progress      - campaign progress
    GET  /campaigns/{id}/jobs          - campaign jobs
    GET  /api/brands                   - list brands (paginated)
    GET  /brands/{id}                  - brand detail
    GET  /brands/{id}/ads              - ads collected for a brand
    GET  /api/ads                      - list ads (paginated)
    GET  /api/ads/{meta_ad_id}         - single ad by meta_ad_id
    GET  /api/ads/{meta_ad_id}/media   - media assets for an ad
    GET  /api/creatives                - list creatives (paginated)
    GET  /api/creatives/{creative_id}  - single creative
    GET  /api/stats                    - overall stats
    GET  /api/scrape-jobs              - list scrape jobs
    GET  /api/scrape-jobs/{job_id}     - single scrape job
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.session import get_session
from app.models import Ad, Brand, Campaign, MediaAsset, ScrapeJob
from app.schemas import AdOut, BrandIn, BrandOut, BrandsIn, CampaignCreate, CampaignOut, CampaignStats
from app.schemas.job import JobOut
from app.schemas.media import MediaAssetOut
from app.services import campaign_service, job_service

logger = logging.getLogger(__name__)

router = APIRouter()


class PaginatedResponse(BaseModel):
    items: list
    total: int
    page: int
    page_size: int
    total_pages: int


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------
@router.get("/health")
async def health(
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict:
    db_ok = False
    try:
        await session.execute(select(func.now()))
        db_ok = True
    except Exception:  # noqa: BLE001
        db_ok = False
    source = settings.meta_source
    return {
        "status": "ok" if db_ok else "degraded",
        "database": "ok" if db_ok else "unreachable",
        "source": {
            "kind": source,
            "transport": settings.meta_internal_transport,
            "has_access_token": bool(settings.meta_access_token),
            "proxy_configured": bool(settings.meta_internal_proxy),
        },
    }


# ---------------------------------------------------------------------------
# Campaigns
# ---------------------------------------------------------------------------
@router.post("/campaigns", response_model=CampaignOut, status_code=201)
async def create_campaign(
    data: CampaignCreate,
    session: AsyncSession = Depends(get_session),
) -> Campaign:
    return await campaign_service.create_campaign(session, data)


@router.post("/campaigns/{campaign_id}/brands", status_code=201)
async def add_campaign_brands(
    campaign_id: int,
    data: BrandsIn,
    session: AsyncSession = Depends(get_session),
) -> dict:
    if await session.get(Campaign, campaign_id) is None:
        raise HTTPException(status_code=404, detail="Campaign not found")
    try:
        brands_added, jobs_created = await campaign_service.add_brands(session, campaign_id, data.brands)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"campaign_id": campaign_id, "brands_added": brands_added, "jobs_created": jobs_created}


@router.post("/campaigns/{campaign_id}/run", status_code=202)
async def run_campaign(
    campaign_id: int,
    concurrency: int | None = Query(default=None, ge=1, le=64),
    source: str | None = Query(default=None, pattern="^(internal|graph|fixture)$"),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict:
    campaign = await session.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail="Campaign not found")
    kind = source or settings.meta_source
    try:
        from app.db.session import get_session_factory
        from app.sources import create_source

        src = create_source(kind)
        campaign_service.start_campaign_run(
            campaign_id,
            src,
            get_session_factory(),
            settings,
            max_concurrency=concurrency,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {
        "campaign_id": campaign_id,
        "status": "started",
        "source": kind,
        "concurrency": concurrency or settings.max_concurrency,
    }


@router.post("/campaigns/{campaign_id}/cancel", status_code=202)
async def cancel_campaign(campaign_id: int) -> dict:
    cancelled = campaign_service.cancel_campaign_run(campaign_id)
    return {"campaign_id": campaign_id, "cancelled": cancelled}


@router.get("/campaigns/{campaign_id}", response_model=CampaignOut)
async def get_campaign(campaign_id: int, session: AsyncSession = Depends(get_session)) -> Campaign:
    campaign = await session.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail="Campaign not found")
    return campaign


@router.get("/campaigns/{campaign_id}/stats", response_model=CampaignStats)
async def campaign_stats(
    campaign_id: int, session: AsyncSession = Depends(get_session)
) -> CampaignStats:
    if await session.get(Campaign, campaign_id) is None:
        raise HTTPException(status_code=404, detail="Campaign not found")
    return await campaign_service.get_campaign_stats(session, campaign_id)


@router.get("/campaigns/{campaign_id}/jobs", response_model=list[JobOut])
async def campaign_jobs(
    campaign_id: int,
    session: AsyncSession = Depends(get_session),
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> list:
    from app.models import ScrapeJob

    result = await session.execute(
        select(ScrapeJob)
        .where(ScrapeJob.campaign_id == campaign_id)
        .order_by(ScrapeJob.id)
        .limit(limit)
        .offset(offset)
    )
    return list(result.scalars().all())


# ---------------------------------------------------------------------------
# Brands
# ---------------------------------------------------------------------------
@router.get("/brands/{brand_id}", response_model=BrandOut)
async def get_brand(brand_id: int, session: AsyncSession = Depends(get_session)) -> Brand:
    brand = await session.get(Brand, brand_id)
    if brand is None:
        raise HTTPException(status_code=404, detail="Brand not found")
    return brand


@router.get("/brands/{brand_id}/ads", response_model=list[AdOut])
async def brand_ads(
    brand_id: int,
    session: AsyncSession = Depends(get_session),
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    data_source: str | None = Query(default="live", description="Filter: live, fixture, or all"),
) -> list:
    if await session.get(Brand, brand_id) is None:
        raise HTTPException(status_code=404, detail="Brand not found")
    query = select(Ad).where(Ad.brand_id == brand_id)
    if data_source and data_source != "all":
        query = query.where(Ad.data_source == data_source)
    result = await session.execute(
        query.order_by(Ad.meta_ad_id).limit(limit).offset(offset)
    )
    return list(result.scalars().all())


# ---------------------------------------------------------------------------
# API endpoints (paginated)
# ---------------------------------------------------------------------------
@router.get("/api/campaigns")
async def list_campaigns(
    session: AsyncSession = Depends(get_session),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
) -> PaginatedResponse:
    total_q = await session.execute(select(func.count()).select_from(Campaign))
    total = int(total_q.scalar_one())
    result = await session.execute(
        select(Campaign).order_by(Campaign.id.desc())
        .limit(page_size).offset((page - 1) * page_size)
    )
    items = [CampaignOut.model_validate(c).model_dump() for c in result.scalars().all()]
    return PaginatedResponse(
        items=items, total=total, page=page, page_size=page_size,
        total_pages=max(1, -(-total // page_size)),
    )


@router.get("/api/campaigns/{campaign_id}/progress")
async def campaign_progress(
    campaign_id: int,
    session: AsyncSession = Depends(get_session),
) -> dict:
    campaign = await session.get(Campaign, campaign_id)
    if campaign is None:
        raise HTTPException(status_code=404, detail="Campaign not found")

    total_q = await session.execute(
        select(func.count()).select_from(ScrapeJob).where(ScrapeJob.campaign_id == campaign_id)
    )
    completed_q = await session.execute(
        select(func.count()).select_from(ScrapeJob).where(
            ScrapeJob.campaign_id == campaign_id, ScrapeJob.status == "COMPLETED"
        )
    )
    failed_q = await session.execute(
        select(func.count()).select_from(ScrapeJob).where(
            ScrapeJob.campaign_id == campaign_id,
            ScrapeJob.status.in_(["FAILED", "DEAD"])
        )
    )
    ads_q = await session.execute(
        select(func.count()).select_from(Ad).where(Ad.campaign_id == campaign_id)
    )

    total = int(total_q.scalar_one())
    completed = int(completed_q.scalar_one())
    failed = int(failed_q.scalar_one())
    ads = int(ads_q.scalar_one())
    remaining = total - completed - failed

    return {
        "campaign_id": campaign_id,
        "status": campaign.status,
        "total_brands": total,
        "completed": completed,
        "failed": failed,
        "remaining": remaining,
        "total_ads": ads,
        "started_at": campaign.started_at.isoformat() if campaign.started_at else None,
        "completed_at": campaign.completed_at.isoformat() if campaign.completed_at else None,
    }


@router.get("/api/brands")
async def list_brands(
    session: AsyncSession = Depends(get_session),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    status: str | None = Query(default=None),
    data_source: str | None = Query(default="live", description="Filter: live, fixture, or all"),
) -> PaginatedResponse:
    query = select(Brand)
    count_query = select(func.count()).select_from(Brand)
    if status:
        query = query.where(Brand.status == status)
        count_query = count_query.where(Brand.status == status)
    if data_source and data_source != "all":
        query = query.where(Brand.data_source == data_source)
        count_query = count_query.where(Brand.data_source == data_source)
    total_q = await session.execute(count_query)
    total = int(total_q.scalar_one())
    result = await session.execute(
        query.order_by(Brand.id).limit(page_size).offset((page - 1) * page_size)
    )
    items = []
    for b in result.scalars().all():
        brand_out = BrandOut.model_validate(b).model_dump()
        # Add ads_count
        ads_count_q = await session.execute(
            select(func.count()).select_from(Ad).where(Ad.brand_id == b.id)
        )
        brand_out["ads_count"] = int(ads_count_q.scalar_one())
        items.append(brand_out)
    return PaginatedResponse(
        items=items, total=total, page=page, page_size=page_size,
        total_pages=max(1, -(-total // page_size)),
    )


@router.get("/api/ads")
async def list_ads(
    session: AsyncSession = Depends(get_session),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    status: str | None = Query(default=None),
    brand_id: int | None = Query(default=None),
    data_source: str | None = Query(default="live", description="Filter: live, fixture, or all"),
) -> PaginatedResponse:
    query = select(Ad)
    count_query = select(func.count()).select_from(Ad)
    if status:
        query = query.where(Ad.status == status)
        count_query = count_query.where(Ad.status == status)
    if brand_id is not None:
        query = query.where(Ad.brand_id == brand_id)
        count_query = count_query.where(Ad.brand_id == brand_id)
    if data_source and data_source != "all":
        query = query.where(Ad.data_source == data_source)
        count_query = count_query.where(Ad.data_source == data_source)
    total_q = await session.execute(count_query)
    total = int(total_q.scalar_one())
    result = await session.execute(
        query.order_by(Ad.id.desc()).limit(page_size).offset((page - 1) * page_size)
    )
    items = [AdOut.model_validate(a).model_dump() for a in result.scalars().all()]
    return PaginatedResponse(
        items=items, total=total, page=page, page_size=page_size,
        total_pages=max(1, -(-total // page_size)),
    )


@router.get("/api/ads/{meta_ad_id}")
async def get_ad_by_meta_id(
    meta_ad_id: str,
    session: AsyncSession = Depends(get_session),
) -> dict:
    result = await session.execute(select(Ad).where(Ad.meta_ad_id == meta_ad_id))
    ad = result.scalar_one_or_none()
    if ad is None:
        raise HTTPException(status_code=404, detail="Ad not found")
    return AdOut.model_validate(ad).model_dump()


@router.get("/api/ads/{meta_ad_id}/media")
async def ad_media(
    meta_ad_id: str,
    session: AsyncSession = Depends(get_session),
) -> list[dict]:
    result = await session.execute(select(Ad).where(Ad.meta_ad_id == meta_ad_id))
    ad = result.scalar_one_or_none()
    if ad is None:
        raise HTTPException(status_code=404, detail="Ad not found")
    media_result = await session.execute(
        select(MediaAsset).where(MediaAsset.ad_id == ad.id)
    )
    return [MediaAssetOut.model_validate(m).model_dump() for m in media_result.scalars().all()]


@router.get("/api/creatives")
async def list_creatives(
    session: AsyncSession = Depends(get_session),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    data_source: str | None = Query(default="live", description="Filter: live, fixture, or all"),
) -> PaginatedResponse:
    # Creatives are deduplicated by sha256 from media assets
    # Join through Ad to filter by data_source
    base_filter = [MediaAsset.sha256.is_not(None), MediaAsset.sha256 != ""]
    if data_source and data_source != "all":
        base_filter.append(Ad.data_source == data_source)

    total_q = await session.execute(
        select(func.count(func.distinct(MediaAsset.sha256)))
        .select_from(MediaAsset)
        .join(Ad, MediaAsset.ad_id == Ad.id)
        .where(*base_filter)
    )
    total = int(total_q.scalar_one())

    # Get unique creative hashes with their first occurrence
    result = await session.execute(
        select(MediaAsset)
        .join(Ad, MediaAsset.ad_id == Ad.id)
        .where(*base_filter)
        .order_by(MediaAsset.id)
        .limit(page_size).offset((page - 1) * page_size)
    )
    items = []
    seen_hashes: set[str] = set()
    for m in result.scalars().all():
        if m.sha256 in seen_hashes:
            continue
        seen_hashes.add(m.sha256)
        # Count usage
        usage_q = await session.execute(
            select(func.count()).select_from(MediaAsset).where(MediaAsset.sha256 == m.sha256)
        )
        usage_count = int(usage_q.scalar_one())
        # Get the ad this creative is linked to
        ad_result = await session.execute(select(Ad).where(Ad.id == m.ad_id))
        ad = ad_result.scalar_one_or_none()
        items.append({
            "creative_id": m.id,
            "sha256": m.sha256,
            "phash": m.phash,
            "media_type": m.media_type,
            "width": m.width,
            "height": m.height,
            "storage_key": m.storage_key,
            "first_seen_at": m.created_at.isoformat() if m.created_at else None,
            "last_seen_at": m.updated_at.isoformat() if m.updated_at else None,
            "usage_count": usage_count,
            "ad_id": m.ad_id,
            "ad_meta_id": ad.meta_ad_id if ad else None,
            "page_name": ad.page_name if ad else None,
        })
    return PaginatedResponse(
        items=items, total=total, page=page, page_size=page_size,
        total_pages=max(1, -(-total // page_size)),
    )


@router.get("/api/creatives/{creative_id}")
async def get_creative(
    creative_id: int,
    session: AsyncSession = Depends(get_session),
) -> dict:
    result = await session.execute(select(MediaAsset).where(MediaAsset.id == creative_id))
    m = result.scalar_one_or_none()
    if m is None:
        raise HTTPException(status_code=404, detail="Creative not found")
    # Count usage across all ads
    usage_q = await session.execute(
        select(func.count()).select_from(MediaAsset).where(MediaAsset.sha256 == m.sha256)
    )
    usage_count = int(usage_q.scalar_one()) if m.sha256 else 0
    # Find all ads using this creative
    all_assets_q = await session.execute(
        select(MediaAsset.ad_id).where(MediaAsset.sha256 == m.sha256).distinct()
    )
    ad_ids = [row[0] for row in all_assets_q.all()]
    ads_info = []
    if ad_ids:
        ads_result = await session.execute(
            select(Ad).where(Ad.id.in_(ad_ids))
        )
        for ad in ads_result.scalars().all():
            ads_info.append({
                "ad_id": ad.id,
                "meta_ad_id": ad.meta_ad_id,
                "page_name": ad.page_name,
                "brand_id": ad.brand_id,
            })
    return {
        "creative_id": m.id,
        "sha256": m.sha256,
        "phash": m.phash,
        "media_type": m.media_type,
        "storage_key": m.storage_key,
        "width": m.width,
        "height": m.height,
        "usage_count": usage_count,
        "ads": ads_info,
    }


@router.get("/api/stats")
async def get_stats(
    session: AsyncSession = Depends(get_session),
    data_source: str | None = Query(default="live", description="Filter: live, fixture, or all"),
) -> dict:
    # Live-only filter for production stats
    live_filter = Ad.data_source == "live" if (data_source and data_source != "all") else None
    live_brand_filter = Brand.data_source == "live" if (data_source and data_source != "all") else None
    live_media_filter = None
    if data_source and data_source != "all":
        # Media assets are linked through ads
        pass  # computed via join below

    def _q(query):
        if live_filter is not None:
            query = query.where(live_filter)
        return query

    def _bq(query):
        if live_brand_filter is not None:
            query = query.where(live_brand_filter)
        return query

    brands_total = int((await session.execute(_bq(select(func.count()).select_from(Brand)))).scalar_one())
    brands_resolved = int((await session.execute(
        _bq(select(func.count()).select_from(Brand).where(Brand.page_id.is_not(None)))
    )).scalar_one())
    brands_failed = int((await session.execute(
        _bq(select(func.count()).select_from(Brand).where(Brand.status == "FAILED"))
    )).scalar_one())
    ads_total = int((await session.execute(_q(select(func.count()).select_from(Ad)))).scalar_one())
    ads_active = int((await session.execute(
        _q(select(func.count()).select_from(Ad).where(Ad.status == "ACTIVE"))
    )).scalar_one())
    creatives_q = select(func.count(func.distinct(MediaAsset.sha256))).where(
        MediaAsset.sha256.is_not(None), MediaAsset.sha256 != ""
    )
    if live_filter is not None:
        creatives_q = creatives_q.select_from(MediaAsset).join(Ad, MediaAsset.ad_id == Ad.id).where(live_filter)
    creatives = int((await session.execute(creatives_q)).scalar_one())
    media_total_q = select(func.count()).select_from(MediaAsset)
    if live_filter is not None:
        media_total_q = media_total_q.join(Ad, MediaAsset.ad_id == Ad.id).where(live_filter)
    media_total = int((await session.execute(media_total_q)).scalar_one())
    media_dl_q = select(func.count()).select_from(MediaAsset).where(MediaAsset.download_status == "COMPLETED")
    if live_filter is not None:
        media_dl_q = media_dl_q.join(Ad, MediaAsset.ad_id == Ad.id).where(live_filter)
    media_downloaded = int((await session.execute(media_dl_q)).scalar_one())
    completed_jobs = int((await session.execute(
        select(func.count()).select_from(ScrapeJob).where(ScrapeJob.status == "COMPLETED")
    )).scalar_one())
    failed_jobs = int((await session.execute(
        select(func.count()).select_from(ScrapeJob).where(
            ScrapeJob.status.in_(["FAILED", "DEAD"])
        )
    )).scalar_one())
    campaigns = int((await session.execute(select(func.count()).select_from(Campaign))).scalar_one())

    return {
        "brands": brands_total,
        "resolved_brands": brands_resolved,
        "failed_brands": brands_failed,
        "ads": ads_total,
        "unique_ads": ads_total,
        "active_ads": ads_active,
        "creatives": creatives,
        "media_assets": media_total,
        "media_downloaded": media_downloaded,
        "completed_jobs": completed_jobs,
        "failed_jobs": failed_jobs,
        "campaigns": campaigns,
    }


@router.get("/api/scrape-jobs")
async def list_scrape_jobs(
    session: AsyncSession = Depends(get_session),
    campaign_id: int | None = Query(default=None),
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
) -> PaginatedResponse:
    query = select(ScrapeJob)
    count_query = select(func.count()).select_from(ScrapeJob)
    if campaign_id is not None:
        query = query.where(ScrapeJob.campaign_id == campaign_id)
        count_query = count_query.where(ScrapeJob.campaign_id == campaign_id)
    if status:
        query = query.where(ScrapeJob.status == status)
        count_query = count_query.where(ScrapeJob.status == status)
    total_q = await session.execute(count_query)
    total = int(total_q.scalar_one())
    result = await session.execute(
        query.order_by(ScrapeJob.id.desc()).limit(page_size).offset((page - 1) * page_size)
    )
    items = [JobOut.model_validate(j).model_dump() for j in result.scalars().all()]
    return PaginatedResponse(
        items=items, total=total, page=page, page_size=page_size,
        total_pages=max(1, -(-total // page_size)),
    )


@router.get("/api/scrape-jobs/{job_id}")
async def get_scrape_job(
    job_id: int,
    session: AsyncSession = Depends(get_session),
) -> dict:
    job = await session.get(ScrapeJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Scrape job not found")
    return JobOut.model_validate(job).model_dump()