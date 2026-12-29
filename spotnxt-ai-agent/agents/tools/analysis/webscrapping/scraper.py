# File: agents/tools/analysis/webscrapping/scraper.py
"""
Smart Hybrid Web Scraper - Platform-Optimized.

On Linux (Azure/Cloud): Uses direct async calls with browser pool (FAST)
On Windows (local dev): Uses thread workaround for event loop conflict

Usage:
    from agents.tools.analysis.webscrapping import scrape_website
    result = await scrape_website("https://example.com")
"""

import asyncio
import sys
import logging
import re
import concurrent.futures
from typing import Optional, Dict, Any
from html.parser import HTMLParser

import httpx
from playwright.async_api import async_playwright, Browser, Playwright

logger = logging.getLogger(__name__)

# Platform detection
IS_WINDOWS = sys.platform.startswith("win")

# Thread pool for Windows only
_executor = concurrent.futures.ThreadPoolExecutor(max_workers=2) if IS_WINDOWS else None

# Global browser for Linux (persistent)
_linux_browser: Optional[Browser] = None
_linux_playwright: Optional[Playwright] = None


class HTMLTextExtractor(HTMLParser):
    """Extracts visible text from HTML."""
    
    def __init__(self):
        super().__init__()
        self.text_parts = []
        self.skip_tags = {'script', 'style', 'head', 'meta', 'link', 'noscript'}
        self.current_tag = None
    
    def handle_starttag(self, tag, attrs):
        self.current_tag = tag.lower()
    
    def handle_endtag(self, tag):
        self.current_tag = None
    
    def handle_data(self, data):
        if self.current_tag not in self.skip_tags:
            text = data.strip()
            if text:
                self.text_parts.append(text)
    
    def get_text(self) -> str:
        return ' '.join(self.text_parts)


def extract_text_from_html(html: str) -> str:
    """Extract visible text from HTML content."""
    parser = HTMLTextExtractor()
    try:
        parser.feed(html)
        return parser.get_text()
    except:
        text = re.sub(r'<script[^>]*>.*?</script>', '', html, flags=re.DOTALL | re.IGNORECASE)
        text = re.sub(r'<style[^>]*>.*?</style>', '', text, flags=re.DOTALL | re.IGNORECASE)
        text = re.sub(r'<[^>]+>', ' ', text)
        return re.sub(r'\s+', ' ', text).strip()


def needs_javascript(html: str, text: str) -> bool:
    """Detect if page needs JavaScript rendering."""
    js_indicators = ['id="root"', 'id="app"', 'ng-app', 'data-reactroot', '__NEXT_DATA__']
    html_lower = html.lower()
    
    for indicator in js_indicators:
        if indicator.lower() in html_lower and len(text) < 500:
            return True
    
    return len(text) < 200 and len(html) > 5000


async def _scrape_fast(url: str, timeout_ms: int) -> Dict[str, Any]:
    """Fast HTTP scraping (no browser)."""
    logs = []
    logs.append(f"[FAST MODE] Fetching: {url}")
    
    try:
        async with httpx.AsyncClient(
            timeout=timeout_ms / 1000,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0.0.0"}
        ) as client:
            response = await client.get(url)
            html = response.text
            text = extract_text_from_html(html)
            logs.append(f"Extracted {len(text)} chars")
            
            if needs_javascript(html, text):
                logs.append("Needs JavaScript - will use browser")
                return {"success": False, "needs_browser": True, "logs": logs}
            
            logs.append("Fast scrape successful!")
            return {"success": True, "scraped_text": text[:10000], "logs": logs, "error": None}
    except Exception as e:
        logs.append(f"Fast mode failed: {e}")
        return {"success": False, "needs_browser": True, "logs": logs}


async def _get_linux_browser() -> Browser:
    """Get or create persistent browser on Linux."""
    global _linux_browser, _linux_playwright
    
    if _linux_browser is None or not _linux_browser.is_connected():
        logger.info("🚀 Starting persistent browser (Linux)")
        _linux_playwright = await async_playwright().start()
        _linux_browser = await _linux_playwright.chromium.launch(
            headless=True,
            args=['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu']
        )
        logger.info("✅ Browser ready!")
    
    return _linux_browser


async def _scrape_browser_linux(url: str, wait_for_selector: Optional[str], timeout_ms: int) -> Dict[str, Any]:
    """Direct browser scraping on Linux (no thread overhead)."""
    logs = []
    logs.append(f"[BROWSER MODE - Linux] Scraping: {url}")
    
    try:
        browser = await _get_linux_browser()
        logs.append("Using persistent browser")
        
        context = await browser.new_context(
            user_agent="Mozilla/5.0 (X11; Linux x86_64) Chrome/120.0.0.0",
            viewport={'width': 1280, 'height': 720},
        )
        
        # Block heavy resources
        await context.route("**/*.{png,jpg,jpeg,gif,svg,ico,woff,woff2}", lambda r: r.abort())
        
        page = await context.new_page()
        logs.append("Navigating...")
        
        await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
        logs.append("Page loaded")
        
        if wait_for_selector:
            try:
                await page.wait_for_selector(wait_for_selector, timeout=10000)
            except:
                pass
        
        text = await page.inner_text("body")
        await page.close()
        await context.close()
        logs.append("Done!")
        
        return {"success": True, "scraped_text": text[:10000], "logs": logs, "error": None}
        
    except Exception as e:
        logs.append(f"Error: {e}")
        return {"success": False, "scraped_text": None, "logs": logs, "error": str(e)}


def _run_browser_windows(url: str, wait_for_selector: Optional[str], timeout_ms: int) -> Dict[str, Any]:
    """Browser scraping on Windows (requires separate event loop)."""
    loop = asyncio.ProactorEventLoop()
    asyncio.set_event_loop(loop)
    
    try:
        return loop.run_until_complete(_scrape_browser_standalone(url, wait_for_selector, timeout_ms))
    finally:
        loop.close()


async def _scrape_browser_standalone(url: str, wait_for_selector: Optional[str], timeout_ms: int) -> Dict[str, Any]:
    """Standalone browser scraping (new browser each time)."""
    logs = []
    logs.append(f"[BROWSER MODE - Windows] Scraping: {url}")
    
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(
                headless=True,
                args=['--no-sandbox', '--disable-dev-shm-usage', '--single-process']
            )
            logs.append("Browser launched")
            
            context = await browser.new_context(viewport={'width': 1280, 'height': 720})
            await context.route("**/*.{png,jpg,jpeg,gif,svg,woff,woff2}", lambda r: r.abort())
            
            page = await context.new_page()
            await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            logs.append("Page loaded")
            
            if wait_for_selector:
                try:
                    await page.wait_for_selector(wait_for_selector, timeout=10000)
                except:
                    pass
            
            text = await page.inner_text("body")
            await browser.close()
            logs.append("Done!")
            
            return {"success": True, "scraped_text": text[:10000], "logs": logs, "error": None}
            
    except Exception as e:
        logs.append(f"Error: {e}")
        return {"success": False, "scraped_text": None, "logs": logs, "error": str(e)}


async def scrape_website(
    url: str,
    wait_for_selector: Optional[str] = None,
    timeout_ms: int = 30000,
    force_browser: bool = False
) -> Dict[str, Any]:
    """
    Smart hybrid scraper - optimized for each platform.
    
    Linux (Azure): Uses persistent browser pool (FAST!)
    Windows (local): Uses thread workaround (slower but works)
    
    Args:
        url: URL to scrape
        wait_for_selector: CSS selector to wait for
        timeout_ms: Timeout in milliseconds
        force_browser: Skip fast mode, use browser directly
    """
    all_logs = []
    
    # If selector specified or force_browser, use browser directly
    if wait_for_selector or force_browser:
        if IS_WINDOWS:
            loop = asyncio.get_event_loop()
            result = await loop.run_in_executor(_executor, _run_browser_windows, url, wait_for_selector, timeout_ms)
        else:
            result = await _scrape_browser_linux(url, wait_for_selector, timeout_ms)
        return result
    
    # Try fast mode first
    fast_result = await _scrape_fast(url, timeout_ms)
    all_logs.extend(fast_result.get("logs", []))
    
    if fast_result.get("success"):
        return fast_result
    
    # Fall back to browser
    if fast_result.get("needs_browser"):
        all_logs.append("Falling back to browser...")
        
        if IS_WINDOWS:
            loop = asyncio.get_event_loop()
            browser_result = await loop.run_in_executor(_executor, _run_browser_windows, url, None, timeout_ms)
        else:
            browser_result = await _scrape_browser_linux(url, None, timeout_ms)
        
        browser_result["logs"] = all_logs + browser_result.get("logs", [])
        return browser_result
    
    return fast_result
