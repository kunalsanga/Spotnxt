# File: agents/tools/analysis/webscrapping/browser_pool.py
"""
Persistent Browser Pool for Playwright.

This module manages a shared browser instance that stays alive between requests,
eliminating the 3-5 second cold start time for each scrape.

The browser is started lazily on first use and cleaned up on application shutdown.
"""

import asyncio
import sys
import logging
import atexit
from typing import Optional
from playwright.async_api import async_playwright, Browser, Playwright

logger = logging.getLogger(__name__)


class BrowserPool:
    """
    Manages a persistent Chromium browser instance.
    
    This dramatically improves performance by avoiding browser startup
    on every request. The browser stays warm and ready.
    """
    
    _instance: Optional['BrowserPool'] = None
    _lock = asyncio.Lock() if sys.platform != "win32" else None
    
    def __init__(self):
        self._playwright: Optional[Playwright] = None
        self._browser: Optional[Browser] = None
        self._initialized = False
        self._loop: Optional[asyncio.AbstractEventLoop] = None
    
    @classmethod
    def get_instance(cls) -> 'BrowserPool':
        """Get the singleton browser pool instance."""
        if cls._instance is None:
            cls._instance = BrowserPool()
        return cls._instance
    
    async def initialize(self) -> None:
        """Initialize the browser (called once on first use)."""
        if self._initialized:
            return
        
        logger.info("🚀 Initializing persistent browser pool...")
        
        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(
            headless=True,
            args=[
                '--disable-blink-features=AutomationControlled',
                '--no-sandbox',
                '--disable-dev-shm-usage',
                '--disable-gpu',
                '--disable-extensions',
                '--disable-infobars',
                '--disable-notifications',
                '--disable-popup-blocking',
            ]
        )
        self._loop = asyncio.get_event_loop()
        self._initialized = True
        
        logger.info("✅ Browser pool initialized - Chromium is warm and ready!")
    
    async def get_browser(self) -> Browser:
        """Get the shared browser instance, initializing if needed."""
        if not self._initialized:
            await self.initialize()
        return self._browser
    
    async def scrape(
        self,
        url: str,
        wait_for_selector: Optional[str] = None,
        timeout_ms: int = 30000
    ) -> dict:
        """
        Scrape a URL using the persistent browser.
        
        This is much faster than launching a new browser each time.
        """
        logs = []
        
        def log(msg: str):
            logger.info(msg)
            logs.append(msg)
        
        log(f"Starting scrape for: {url}")
        
        try:
            browser = await self.get_browser()
            log("Using warm browser instance")
            
            # Create a new context for isolation (cookies, storage, etc.)
            context = await browser.new_context(
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                viewport={'width': 1920, 'height': 1080},
                locale='en-US',
            )
            
            page = await context.new_page()
            log("Navigating to URL...")
            
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                log("Page loaded (DOM content loaded)")
                
                # Wait for dynamic content if selector provided
                if wait_for_selector:
                    log(f"Waiting for selector: {wait_for_selector}")
                    try:
                        await page.wait_for_selector(wait_for_selector, timeout=timeout_ms)
                        log("Selector found, dynamic content loaded.")
                    except Exception:
                        log(f"Warning: Selector not found within timeout. Extracting anyway.")
                
                log("Extracting visible text from body...")
                text = await page.inner_text("body")
                
                return {
                    "success": True,
                    "scraped_text": text[:10000],
                    "logs": logs,
                    "error": None
                }
                
            finally:
                await page.close()
                await context.close()
                log("Page and context closed. Scraping completed.")
                
        except Exception as e:
            error_msg = f"Scraping error: {str(e)}"
            log(f"Error: {error_msg}")
            return {
                "success": False,
                "scraped_text": None,
                "logs": logs,
                "error": error_msg
            }
    
    async def close(self) -> None:
        """Close the browser and cleanup resources."""
        if self._browser:
            await self._browser.close()
            self._browser = None
        if self._playwright:
            await self._playwright.stop()
            self._playwright = None
        self._initialized = False
        logger.info("🛑 Browser pool closed.")


# Global instance
_browser_pool: Optional[BrowserPool] = None


def get_browser_pool() -> BrowserPool:
    """Get the global browser pool instance."""
    global _browser_pool
    if _browser_pool is None:
        _browser_pool = BrowserPool()
    return _browser_pool
