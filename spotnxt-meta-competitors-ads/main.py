import sys
import asyncio
from datetime import datetime
from typing import List, Dict, Any, Optional

# Fix for psycopg async connection on Windows
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from fastapi import FastAPI, HTTPException, Header, Depends, status, Query
from sqlalchemy.ext.asyncio import AsyncSession
import uvicorn

from config import settings
from db import init_db, get_db, engine
from schemas import (
    ScrapeRequest,
    ScrapeResponse,
    BatchScrapeRequest,
    BatchScrapeResponse,
    CompetitorAdItem,
    RAGIngestRequest,
    BatchRAGIngestRequest,
    RAGRetrieveGenerationRequest,
    RAGRefreshConfigRequest,
    BrandIntelligenceSummary,
    BrandSummariesResponse,
)
from scraper.meta_scraper import MetaAdsScraper
from rag import (
    run_competitor_rag_pipeline,
    retrieve_for_generation,
    retrieve_for_analysis,
)
from services.intelligence_service import IntelligenceService
from services.laya_service import LayaError, LayaService
from services.laya_decision_service import analyze_and_store, serialize_decision
from brand_config import LENDING_BRANDS, LENDING_NICHE, LENDING_COUNTRY

from contextlib import asynccontextmanager

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initializes RAG database tables and pgvector extension on service startup."""
    await init_db()
    yield
    await engine.dispose()

app = FastAPI(
    title=settings.SERVICE_NAME,
    description="Dedicated microservice for Meta Ad Library scraping with Playwright & RAG Intelligence Layer.",
    version="2.0.0",
    lifespan=lifespan,
)

scraper = MetaAdsScraper()


async def verify_api_key(x_api_key: str = Header(None)):
    """Verifies X-API-Key header if SCRAPER_API_KEY is configured."""
    if settings.SCRAPER_API_KEY and x_api_key != settings.SCRAPER_API_KEY:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid or missing X-API-Key header."
        )


@app.get("/health")
async def health_check():
    """Health check endpoint to verify service readiness."""
    return {
        "status": "healthy",
        "service": settings.SERVICE_NAME,
        "timestamp": datetime.utcnow().isoformat(),
        "config": {
            "max_concurrent": settings.MAX_CONCURRENT_SCRAPES,
            "overall_timeout": settings.OVERALL_TIMEOUT_SECONDS,
            "proxy_configured": bool(settings.PROXY_SERVER),
            "api_key_enabled": bool(settings.SCRAPER_API_KEY),
            "rag_db_configured": bool(settings.COMPETITOR_DB_URL),
            "laya_enabled": bool(settings.LAYA_ENABLED and settings.LAYA_BASE_URL),
        },
    }


@app.post("/api/v1/scrape", response_model=ScrapeResponse, dependencies=[Depends(verify_api_key)])
async def scrape_competitor_endpoint(req: ScrapeRequest):
    """
    Scrape Meta Ad Library for a single competitor.
    """
    if not req.competitor_name.strip():
        raise HTTPException(
            status_code=400, detail="competitor_name cannot be empty"
        )

    def _run_scraper_in_proactor_thread():
        import sys
        if sys.platform == "win32":
            asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            return loop.run_until_complete(
                scraper.run(
                    competitor_name=req.competitor_name,
                    country_code=req.country_code,
                    max_ads=req.max_ads,
                )
            )
        finally:
            loop.close()

    loop = asyncio.get_running_loop()
    res = await loop.run_in_executor(None, _run_scraper_in_proactor_thread)

    if "error" in res:
        return ScrapeResponse(
            competitor_name=req.competitor_name,
            country_code=req.country_code,
            status="error",
            ads_count=0,
            creatives=[],
            scraped_at=datetime.utcnow().isoformat(),
            error_message=res["error"],
        )

    creatives = [
        CompetitorAdItem(**ad) for ad in res.get("ads", [])
    ]

    return ScrapeResponse(
        competitor_name=req.competitor_name,
        country_code=req.country_code,
        status="success" if creatives else "no_results",
        ads_count=len(creatives),
        creatives=creatives,
        scraped_at=datetime.utcnow().isoformat(),
    )


@app.post("/api/v1/scrape/batch", response_model=BatchScrapeResponse, dependencies=[Depends(verify_api_key)])
async def scrape_batch_endpoint(req: BatchScrapeRequest):
    """
    Scrape Meta Ad Library for multiple competitors in parallel (capped by MAX_CONCURRENT_SCRAPES).
    """
    if not req.competitors:
        raise HTTPException(status_code=400, detail="competitors list cannot be empty")

    semaphore = asyncio.Semaphore(settings.MAX_CONCURRENT_SCRAPES)

    async def _bounded_scrape(name: str):
        async with semaphore:
            single_req = ScrapeRequest(
                competitor_name=name,
                country_code=req.country_code,
                max_ads=req.max_ads_per_competitor,
            )
            return await scrape_competitor_endpoint(single_req)

    tasks = [_bounded_scrape(c) for c in req.competitors]
    results = await asyncio.gather(*tasks, return_exceptions=False)

    successful = sum(1 for r in results if r.status == "success")

    return BatchScrapeResponse(
        total_competitors=len(req.competitors),
        successful_scrapes=successful,
        results=results,
    )


# ======================================================
# RAG Intelligence Layer Endpoints
# ======================================================

@app.post("/api/v1/rag/ingest", dependencies=[Depends(verify_api_key)])
async def rag_ingest_endpoint(req: RAGIngestRequest, db: AsyncSession = Depends(get_db)):
    """
    Step 1 - Step 8: Runs full RAG Pipeline for a competitor:
    Scrape -> Staging -> Diffing -> Relative Percentile Selection -> LLM Tagging -> Vector Embedding -> Rollups.
    """
    if not req.competitor_name.strip():
        raise HTTPException(status_code=400, detail="competitor_name cannot be empty")

    res = await run_competitor_rag_pipeline(
        competitor_name=req.competitor_name,
        niche=req.niche,
        country_code=req.country_code,
        max_ads=req.max_ads,
        priority_level=req.priority_level,
        force_retag=req.force_retag,
        db=db,
    )
    return res


@app.post("/api/v1/rag/ingest/batch", dependencies=[Depends(verify_api_key)])
async def rag_ingest_batch_endpoint(req: BatchRAGIngestRequest):
    """
    Runs full RAG pipeline for multiple competitors in parallel (capped by MAX_CONCURRENT_SCRAPES).
    Each parallel task creates its own isolated AsyncSessionLocal database session.
    """
    if not req.competitors:
        raise HTTPException(status_code=400, detail="competitors list cannot be empty")

    semaphore = asyncio.Semaphore(settings.MAX_CONCURRENT_SCRAPES)

    async def _bounded_rag_ingest(comp_name: str):
        async with semaphore:
            try:
                return await run_competitor_rag_pipeline(
                    competitor_name=comp_name,
                    niche=req.niche,
                    country_code=req.country_code,
                    max_ads=req.max_ads,
                    priority_level=req.priority_level,
                    force_retag=req.force_retag,
                    db=None,  # Dedicated session per concurrent worker
                )
            except Exception as e:
                logger.error(f"[BATCH_INGEST] ❌ Competitor '{comp_name}' failed: {e}", exc_info=True)
                return {
                    "competitor_name": comp_name,
                    "status": "error",
                    "error": str(e),
                }

    results = await asyncio.gather(*[_bounded_rag_ingest(c) for c in req.competitors])
    return {
        "status": "success",
        "total_competitors": len(req.competitors),
        "results": results,
    }


@app.post("/api/v1/rag/retrieve-generation", dependencies=[Depends(verify_api_key)])
async def rag_retrieve_generation_endpoint(req: RAGRetrieveGenerationRequest, db: AsyncSession = Depends(get_db)):
    """
    Step 7 Retrieval Function 1: retrieve_for_generation
    Vector similarity search against structural winning patterns filtered by niche/funnel/destination.
    """
    matches = await retrieve_for_generation(
        db=db,
        niche=req.niche,
        funnel_stage=req.funnel_stage,
        destination_type=req.destination_type,
        query_text=req.query_text,
        top_k=req.top_k,
    )
    return {
        "status": "success",
        "total_matches": len(matches),
        "structural_winning_patterns": matches,
    }


@app.get("/api/v1/rag/retrieve-analysis", dependencies=[Depends(verify_api_key)])
async def rag_retrieve_analysis_endpoint(
    competitor_id_or_niche: str = Query(..., description="Target competitor name or niche filter"),
    db: AsyncSession = Depends(get_db)
):
    """
    Step 7 Retrieval Function 2: retrieve_for_analysis
    Returns rolled-up benchmark trends, volume trends, pattern frequencies, and longevity distributions.
    """
    res = await retrieve_for_analysis(db=db, competitor_id_or_niche=competitor_id_or_niche)
    return res


# ======================================================
# Intelligence Layer Endpoints
# ======================================================


@app.get("/api/v1/brands/{brand}/intelligence", dependencies=[Depends(verify_api_key)])
async def brand_intelligence_endpoint(brand: str, db: AsyncSession = Depends(get_db)):
    """
    Get aggregated intelligence profile for a brand.
    Includes: active ad count, unique creatives, platform stats, targeting, top creative.
    """
    result = await IntelligenceService.get_brand_intelligence(db, brand)
    return result


@app.get("/api/v1/brands/{brand}/ads", dependencies=[Depends(verify_api_key)])
async def brand_ads_endpoint(
    brand: str,
    limit: int = Query(default=50, description="Max ads to return"),
    db: AsyncSession = Depends(get_db)
):
    """
    Get all active ads for a brand with full intelligence fields.
    """
    from sqlalchemy import select, or_
    from models import CompetitorAdStaging
    from brand_config import get_brand_db_keys

    db_keys = get_brand_db_keys(brand)
    key_conds = [CompetitorAdStaging.competitor_id.ilike(k) for k in db_keys]

    stmt = (
        select(CompetitorAdStaging)
        .where(
            or_(*key_conds),
            CompetitorAdStaging.is_active == True,
        )
        .order_by(CompetitorAdStaging.high_signal_score.desc().nullslast())
        .limit(limit)
    )
    res = await db.execute(stmt)
    ads = res.scalars().all()

    return {
        "brand": brand,
        "count": len(ads),
        "ads": [
            {
                "ad_id": ad.ad_id,
                "page_name": ad.page_name,
                "page_id": ad.page_id,
                "ad_library_url": ad.ad_library_url,
                "primary_text": ad.ad_copy_text,
                "headline": ad.headline,
                "description": ad.description,
                "cta": ad.cta_type,
                "landing_url": ad.landing_url,
                "media_type": ad.media_type,
                "image_url": ad.image_url,
                "video_url": ad.video_url,
                "thumbnail_url": ad.thumbnail_url,
                "start_date": ad.start_date.isoformat() if ad.start_date else None,
                "days_running": ad.days_running or ad.days_active,
                "platforms": ad.platforms,
                "platform_count": ad.platform_count,
                "countries": ad.countries,
                "age_min": ad.age_min,
                "age_max": ad.age_max,
                "creative_id": ad.creative_id,
                "creative_reuse_count": ad.creative_reuse_count,
                "advertiser_active_ad_count": ad.advertiser_active_ad_count,
                "actual_spend": ad.actual_spend,
                "actual_reach": ad.actual_reach,
                "estimated_spend": ad.estimated_spend,
                "estimation_method": ad.estimation_method,
                "high_signal_score": ad.high_signal_score,
                "signal_reasons": ad.signal_reasons,
                "high_signal_creative": ad.high_signal_creative,
            }
            for ad in ads
        ],
    }


@app.get("/api/v1/brands/{brand}/top-ads", dependencies=[Depends(verify_api_key)])
async def brand_top_ads_endpoint(
    brand: str,
    limit: int = Query(default=20, description="Max top ads to return"),
    db: AsyncSession = Depends(get_db)
):
    """
    Get top/high-signal ads for a brand, sorted by signal_score.
    Returns the stored brand summary snapshot when available, otherwise falls back
    to a live ranking of the brand's ads by high_signal_score.
    """
    stored_top_ads = await IntelligenceService.get_brand_summary_top_ads(db, brand)
    if stored_top_ads is not None:
        limited = stored_top_ads[:limit] if limit and limit > 0 else stored_top_ads
        return {
            "brand": brand,
            "source": "brand_intelligence_summary",
            "count": len(limited),
            "ads": limited,
        }

    result = await IntelligenceService.get_top_ads(db, brand, limit)
    return {
        "brand": brand,
        "source": "live_query",
        "count": len(result),
        "ads": result,
    }


@app.get("/api/v1/brands/{brand}/creatives", dependencies=[Depends(verify_api_key)])
async def brand_creatives_endpoint(brand: str, db: AsyncSession = Depends(get_db)):
    """
    Get creative reuse analysis for a brand.
    Shows which creatives are reused across multiple ads.
    """
    result = await IntelligenceService.get_creative_analysis(db, brand)
    return {
        "brand": brand,
        "count": len(result),
        "creatives": result,
    }


@app.get("/api/v1/brands/{brand}/summary", dependencies=[Depends(verify_api_key)])
async def brand_summary_endpoint(brand: str, db: AsyncSession = Depends(get_db)):
    """
    Get a concise summary for a brand.
    """
    intel = await IntelligenceService.get_brand_intelligence(db, brand)
    return intel


# ======================================================
# Brand-Level Intelligence Summary Endpoints
# ======================================================


@app.get("/api/v1/brand-summaries", response_model=BrandSummariesResponse, dependencies=[Depends(verify_api_key)])
async def all_brand_summaries_endpoint(
    niche: Optional[str] = Query(default="fintech_lending", description="Filter by niche; pass 'all' for every niche"),
    active_only: bool = Query(default=False, description="Only return brands with active_ads > 0"),
    db: AsyncSession = Depends(get_db)
):
    """
    Stored brand-level intelligence summaries for all brands.
    Includes total ads, estimated total spend (estimates only — actual Meta spend
    tracked separately), and top/high-signal ads ranked by derived signal score.
    """
    niche_filter = None if niche == "all" else niche
    summaries = await IntelligenceService.get_all_brand_summaries(db, niche=niche_filter, active_only=active_only)
    return {
        "count": len(summaries),
        "summaries": summaries,
    }


@app.get("/api/v1/brands/{brand}/intelligence-summary", response_model=BrandIntelligenceSummary, dependencies=[Depends(verify_api_key)])
async def brand_intelligence_summary_endpoint(brand: str, db: AsyncSession = Depends(get_db)):
    """
    Stored brand-level intelligence summary for one brand (alias/case-insensitive lookup).
    """
    summary = await IntelligenceService.get_brand_summary(db, brand)
    if summary is None:
        raise HTTPException(status_code=404, detail=f"No brand summary found for '{brand}'. Run collection first.")
    return summary


@app.get("/api/v1/brands/{brand}/top-ads", dependencies=[Depends(verify_api_key)])
async def brand_top_ads_endpoint(
    brand: str,
    limit: int = Query(default=20, description="Max top ads to return"),
    db: AsyncSession = Depends(get_db)
):
    """
    Get top/high-signal ads for a brand, sorted by signal_score.
    Returns the stored brand summary snapshot when available, otherwise falls back
    to a live ranking of the brand's ads by high_signal_score.
    """
    stored_top_ads = await IntelligenceService.get_brand_summary_top_ads(db, brand)
    if stored_top_ads is not None:
        limited = stored_top_ads[:limit] if limit and limit > 0 else stored_top_ads
        return {
            "brand": brand,
            "source": "brand_intelligence_summary",
            "count": len(limited),
            "ads": limited,
        }

    result = await IntelligenceService.get_top_ads(db, brand, limit)
    return {
        "brand": brand,
        "source": "live_query",
        "count": len(result),
        "ads": result,
    }


@app.get("/api/v1/ads/{ad_id}", dependencies=[Depends(verify_api_key)])
async def get_ad_detail_endpoint(ad_id: str, db: AsyncSession = Depends(get_db)):
    """
    Get full details for a single ad by ID.
    """
    from sqlalchemy import select
    from models import CompetitorAdStaging

    stmt = select(CompetitorAdStaging).where(CompetitorAdStaging.ad_id == ad_id)
    res = await db.execute(stmt)
    ad = res.scalar_one_or_none()

    if not ad:
        raise HTTPException(status_code=404, detail=f"Ad '{ad_id}' not found")

    return {
        "ad_id": ad.ad_id,
        "brand": ad.competitor_id,
        "page_name": ad.page_name,
        "page_id": ad.page_id,
        "ad_library_url": ad.ad_library_url,
        "primary_text": ad.ad_copy_text,
        "headline": ad.headline,
        "description": ad.description,
        "cta": ad.cta_type,
        "landing_url": ad.landing_url,
        "media_type": ad.media_type,
        "image_url": ad.image_url,
        "video_url": ad.video_url,
        "thumbnail_url": ad.thumbnail_url,
        "start_date": ad.start_date.isoformat() if ad.start_date else None,
        "days_running": ad.days_running or ad.days_active,
        "platforms": ad.platforms,
        "platform_count": ad.platform_count,
        "countries": ad.countries,
        "age_min": ad.age_min,
        "age_max": ad.age_max,
        "gender": ad.gender,
        "creative_id": ad.creative_id,
        "creative_reuse_count": ad.creative_reuse_count,
        "advertiser_active_ad_count": ad.advertiser_active_ad_count,
        "actual_spend": ad.actual_spend,
        "actual_reach": ad.actual_reach,
        "actual_impressions": ad.actual_impressions,
        "estimated_spend": ad.estimated_spend,
        "estimated_reach": ad.estimated_reach,
        "estimation_method": ad.estimation_method,
        "estimation_inputs": ad.estimation_inputs,
        "high_signal_score": ad.high_signal_score,
        "signal_reasons": ad.signal_reasons,
        "high_signal_creative": ad.high_signal_creative,
        "created_at": ad.created_at.isoformat() if ad.created_at else None,
        "updated_at": ad.updated_at.isoformat() if ad.updated_at else None,
    }


@app.post("/api/v1/ads/{ad_id}/laya-analysis", dependencies=[Depends(verify_api_key)])
async def laya_ad_analysis_endpoint(ad_id: str, db: AsyncSession = Depends(get_db)):
    """Run an on-demand Laya decision over existing staged ad intelligence."""
    from sqlalchemy import select
    from models import CompetitorAdStaging

    result = await db.execute(select(CompetitorAdStaging).where(CompetitorAdStaging.ad_id == ad_id))
    ad = result.scalar_one_or_none()
    if ad is None:
        raise HTTPException(status_code=404, detail=f"Ad '{ad_id}' not found")
    try:
        return await analyze_and_store(db, ad)
    except LayaError as exc:
        await db.rollback()
        raise HTTPException(status_code=503, detail="Laya analysis is unavailable") from exc


@app.get("/api/v1/ads/{ad_id}/laya-analysis", dependencies=[Depends(verify_api_key)])
async def get_laya_ad_analysis_endpoint(ad_id: str, db: AsyncSession = Depends(get_db)):
    from sqlalchemy import select
    from models import LayaAdDecision

    result = await db.execute(select(LayaAdDecision).where(LayaAdDecision.ad_id == ad_id))
    row = result.scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail=f"No Laya decision found for ad '{ad_id}'")
    return serialize_decision(row)


@app.get("/api/v1/brands/{brand}/laya-insights", dependencies=[Depends(verify_api_key)])
async def brand_laya_insights_endpoint(brand: str, limit: int = Query(default=100, le=500), db: AsyncSession = Depends(get_db)):
    from sqlalchemy import select, or_
    from models import LayaAdDecision
    from brand_config import get_brand_db_keys

    conditions = [LayaAdDecision.brand.ilike(name) for name in get_brand_db_keys(brand)]
    result = await db.execute(select(LayaAdDecision).where(or_(*conditions)).order_by(LayaAdDecision.updated_at.desc()).limit(limit))
    decisions = result.scalars().all()
    return {"brand": brand, "count": len(decisions), "decisions": [serialize_decision(item) for item in decisions]}


@app.get("/api/v1/creatives/{creative_id}", dependencies=[Depends(verify_api_key)])
async def get_creative_detail_endpoint(creative_id: str, db: AsyncSession = Depends(get_db)):
    """
    Get details for a creative and all ads using it.
    """
    from models import CreativeReuse

    stmt = select(CreativeReuse).where(CreativeReuse.creative_id == creative_id)
    res = await db.execute(stmt)
    cr = res.scalar_one_or_none()

    if not cr:
        raise HTTPException(status_code=404, detail=f"Creative '{creative_id}' not found")

    return {
        "creative_id": cr.creative_id,
        "competitor_id": cr.competitor_id,
        "reuse_count": cr.reuse_count,
        "ad_ids": cr.ad_ids,
        "media_type": cr.media_type,
        "media_url": cr.media_url,
        "is_high_signal": cr.is_high_signal,
        "first_seen": cr.first_seen.isoformat() if cr.first_seen else None,
        "last_seen": cr.last_seen.isoformat() if cr.last_seen else None,
    }


@app.get("/api/v1/brands/{brand}/export", dependencies=[Depends(verify_api_key)])
async def brand_export_endpoint(
    brand: str,
    format: str = Query(default="json", description="Export format: json or csv"),
    db: AsyncSession = Depends(get_db)
):
    """
    Export all active ads for a brand in a flat, usable format.
    Supports JSON and CSV.
    """
    import csv
    import io
    from fastapi.responses import StreamingResponse

    data = await IntelligenceService.export_brand_ads_csv(db, brand)

    if format == "csv" and data:
        output = io.StringIO()
        writer = csv.DictWriter(output, fieldnames=data[0].keys())
        writer.writeheader()
        writer.writerows(data)
        output.seek(0)
        return StreamingResponse(
            iter([output.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition": f"attachment; filename={brand}_ads_export.csv"},
        )

    return {
        "brand": brand,
        "count": len(data),
        "ads": data,
    }


@app.post("/api/v1/intelligence/collect-lending-brands", dependencies=[Depends(verify_api_key)])
async def collect_lending_brands_endpoint(
    max_ads: int = Query(default=50, description="Max ads per brand"),
    force_retag: bool = Query(default=False, description="Force re-tagging"),
    db: AsyncSession = Depends(get_db)
):
    """
    Run the full intelligence pipeline for all tracked lending brands.
    Collects ads, computes creative reuse, scoring, and brand intelligence.
    """
    import time
    import logging

    logger = logging.getLogger("lending_collection")
    start_time = time.time()
    results = []

    semaphore = asyncio.Semaphore(settings.MAX_CONCURRENT_SCRAPES)

    async def _collect_single_brand(brand: str):
        async with semaphore:
            brand_start = time.time()
            try:
                # 1. Run RAG pipeline (scrape + diff + tag + embed)
                pipeline_result = await run_competitor_rag_pipeline(
                    competitor_name=brand,
                    niche=LENDING_NICHE,
                    country_code=LENDING_COUNTRY,
                    max_ads=max_ads,
                    priority_level="high_priority_rival",
                    force_retag=force_retag,
                    db=db,
                )

                # 2. Resolve brand page
                resolution = await IntelligenceService.resolve_brand_page(
                    db, brand, niche=LENDING_NICHE, country_code=LENDING_COUNTRY
                )

                # 3. Compute advertiser scale
                scale = await IntelligenceService.compute_advertiser_scale(db, brand)

                # 4. Compute creative reuse
                reuse = await IntelligenceService.compute_creative_reuse(db, brand)

                # 5. Score all ads
                await IntelligenceService.score_all_ads(db, brand)

                # 6. Refresh brand-level intelligence summary (idempotent upsert)
                brand_summary = await IntelligenceService.refresh_brand_summary(
                    db, brand, niche=LENDING_NICHE, country_code=LENDING_COUNTRY
                )

                await db.commit()

                brand_duration = time.time() - brand_start

                return {
                    "brand": brand,
                    "status": "success",
                    "resolution": resolution,
                    "pipeline": pipeline_result,
                    "advertiser_scale": scale,
                    "creative_reuse_count": len(reuse),
                    "brand_summary": {
                        "total_collected_ads": brand_summary["total_collected_ads"],
                        "active_ads": brand_summary["active_ads"],
                        "inactive_ads": brand_summary["inactive_ads"],
                        "estimated_total_spend": brand_summary["estimated_total_spend"],
                        "top_ads_count": brand_summary["top_ads_count"],
                    },
                    "duration_seconds": round(brand_duration, 2),
                }
            except Exception as e:
                logger.error(f"[LENDING_COLLECTION] ❌ Brand '{brand}' failed: {e}", exc_info=True)
                return {
                    "brand": brand,
                    "status": "error",
                    "error": str(e),
                    "duration_seconds": round(time.time() - brand_start, 2),
                }

    tasks = [_collect_single_brand(b) for b in LENDING_BRANDS]
    results = await asyncio.gather(*tasks)

    total_duration = time.time() - start_time
    successful = sum(1 for r in results if r.get("status") == "success")
    total_ads = sum(r.get("pipeline", {}).get("total_scraped", 0) for r in results)

    return {
        "status": "success",
        "total_brands": len(LENDING_BRANDS),
        "successful": successful,
        "failed": len(LENDING_BRANDS) - successful,
        "total_ads_collected": total_ads,
        "total_duration_seconds": round(total_duration, 2),
        "brands_per_minute": round(len(LENDING_BRANDS) / (total_duration / 60), 2) if total_duration > 0 else 0,
        "ads_per_minute": round(total_ads / (total_duration / 60), 2) if total_duration > 0 else 0,
        "results": results,
    }


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    uvicorn.run("main:app", host=settings.HOST, port=settings.PORT, reload=True, loop="asyncio")
