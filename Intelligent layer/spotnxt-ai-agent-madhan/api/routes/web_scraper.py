# File: api/routes/web_scraper.py
"""
API routes for the Web Scraping module.

This router exposes the plug-and-play scraping functionality via REST endpoints.
"""

from fastapi import APIRouter, HTTPException, status

from agents.tools.analysis.webscrapping import scrape_website
from schemas.meta.schemas import ScrapeRequest, ScrapeResponse


router = APIRouter(
    prefix="/web-scraper",
    tags=["Web Scraper"]
)


@router.post(
    "/scrape",
    response_model=ScrapeResponse,
    summary="Scrape a website",
    description="Extracts visible text content from a given URL using Playwright."
)
async def scrape_endpoint(request: ScrapeRequest) -> ScrapeResponse:
    """
    Scrape the visible text content from a URL.

    - **url**: The target URL to scrape (required).
    - **wait_for_selector**: Optional CSS selector to wait for (for dynamic content).
    - **timeout_ms**: Maximum time to wait in milliseconds (default: 30000).
    - **force_browser**: Skip fast mode and use browser directly (default: false).
    """
    result = await scrape_website(
        url=str(request.url),
        wait_for_selector=request.wait_for_selector,
        timeout_ms=request.timeout_ms,
        force_browser=request.force_browser or False
    )

    if not result["success"]:
        # Still return 200 with error info in body, so client can see logs
        pass

    return ScrapeResponse(
        success=result["success"],
        scraped_text=result.get("scraped_text"),
        logs=result.get("logs", []),
        error=result.get("error")
    )
