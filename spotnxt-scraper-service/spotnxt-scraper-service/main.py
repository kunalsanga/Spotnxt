import sys
import asyncio
from datetime import datetime
from typing import List

# Fix for Playwright subprocess creation on Windows
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

from fastapi import FastAPI, HTTPException
import uvicorn

from config import settings
from schemas import (
    ScrapeRequest,
    ScrapeResponse,
    BatchScrapeRequest,
    BatchScrapeResponse,
    CompetitorAdItem,
)
from scraper.meta_scraper import MetaAdsScraper

app = FastAPI(
    title=settings.SERVICE_NAME,
    description="Dedicated microservice for Meta Ad Library scraping with Playwright.",
    version="1.0.0",
)

scraper = MetaAdsScraper()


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
        },
    }


@app.post("/api/v1/scrape", response_model=ScrapeResponse)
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

    res = await asyncio.to_thread(_run_scraper_in_proactor_thread)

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


@app.post("/api/v1/scrape/batch", response_model=BatchScrapeResponse)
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


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    uvicorn.run("main:app", host=settings.HOST, port=settings.PORT, reload=True, loop="asyncio")
