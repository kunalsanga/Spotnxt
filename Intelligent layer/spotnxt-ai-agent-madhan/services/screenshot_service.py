# services/screenshot_service.py
"""
Landing Page Screenshot Service

Captures a screenshot of a URL using Playwright (headless Chromium).
Returns the screenshot as a base64 data URI — no file storage needed.

Platform-aware:
  - Windows: Uses a separate event loop thread (Playwright + asyncio conflict)
  - Linux:   Direct async calls
"""

import asyncio
import base64
import logging
import sys
import concurrent.futures
from typing import Optional

from playwright.async_api import async_playwright

logger = logging.getLogger("screenshot_service")

# Platform detection (same pattern as scraper.py)
IS_WINDOWS = sys.platform.startswith("win")
_executor = concurrent.futures.ThreadPoolExecutor(max_workers=1) if IS_WINDOWS else None


async def _capture_screenshot_async(url: str) -> Optional[bytes]:
    """Core screenshot logic using Playwright. Returns PNG bytes."""
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"]
            )
            context = await browser.new_context(
                viewport={"width": 1280, "height": 720},
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0.0.0 Safari/537.36",
            )
            page = await context.new_page()

            # Navigate and wait for content
            await page.goto(url, wait_until="domcontentloaded", timeout=45000)

            # Small wait for any animations/lazy content
            await page.wait_for_timeout(1500)

            # Capture screenshot as bytes (no file save)
            screenshot_bytes = await page.screenshot(full_page=False)

            await browser.close()
            return screenshot_bytes

    except Exception as e:
        logger.error(f"[SCREENSHOT] Failed to capture {url}: {e}")
        return None


def _capture_screenshot_windows(url: str) -> Optional[bytes]:
    """Windows wrapper: runs Playwright in a new event loop on a thread."""
    loop = asyncio.ProactorEventLoop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(_capture_screenshot_async(url))
    finally:
        loop.close()


async def capture_landing_page_screenshot(url: str) -> Optional[str]:
    """
    Capture a screenshot of the given URL.

    Returns:
        A base64 data URI string (e.g., 'data:image/png;base64,...')
        that can be used directly in an <img src="..."> tag.
        Returns None if the capture fails.
    """
    if not url:
        return None

    logger.info(f"[SCREENSHOT] Capturing: {url}")

    try:
        if IS_WINDOWS:
            loop = asyncio.get_event_loop()
            screenshot_bytes = await loop.run_in_executor(
                _executor, _capture_screenshot_windows, url
            )
        else:
            screenshot_bytes = await _capture_screenshot_async(url)

        if screenshot_bytes:
            b64_str = base64.b64encode(screenshot_bytes).decode("utf-8")
            data_uri = f"data:image/png;base64,{b64_str}"
            logger.info(f"[SCREENSHOT] ✅ Captured {url} ({len(screenshot_bytes)} bytes)")
            return data_uri
        else:
            return None

    except Exception as e:
        logger.error(f"[SCREENSHOT] Error: {e}")
        return None
