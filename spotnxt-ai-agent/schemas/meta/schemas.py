# File: agents/tools/analysis/webscrapping/schemas.py
"""
Pydantic schemas for Web Scraping requests and responses.
"""

from typing import Optional, List
from pydantic import BaseModel, HttpUrl


class ScrapeRequest(BaseModel):
    """Request model for the scrape endpoint."""
    url: HttpUrl
    wait_for_selector: Optional[str] = None
    timeout_ms: Optional[int] = 30000
    force_browser: Optional[bool] = False  # Skip fast mode, use browser directly


class ScrapeResponse(BaseModel):
    """Response model for the scrape endpoint."""
    success: bool
    scraped_text: Optional[str] = None
    logs: List[str] = []
    error: Optional[str] = None
