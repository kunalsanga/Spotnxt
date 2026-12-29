import logging
from typing import AsyncGenerator, Tuple, Any
from playwright.async_api import async_playwright, Page, Browser
from app.interfaces.i_scraper import IScraper
from app.config import settings
from app.scraper.locators import MetaLocators
import urllib.parse
import asyncio

logger = logging.getLogger("scraper.meta_scraper")

class MetaAdsScraper(IScraper):
    def __init__(self):
        self.playwright = None
        self.browser = None
        self.context = None
        self.page = None

    async def initialize(self):
        if self.browser:
            return
        self.playwright = await async_playwright().start()
        self.browser = await self.playwright.chromium.launch(headless=settings.HEADLESS)
        self.context = await self.browser.new_context(
            viewport={'width': 1280, 'height': 800},
            user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        )

    async def open_meta_ads(self) -> None:
        if not self.browser:
            await self.initialize()
        if not self.page:
            self.page = await self.context.new_page()

    async def search_brand(self, target: str) -> None:
        logger.info(f"Navigating to Meta Ads for brand: {target}")
        query = urllib.parse.quote_plus(target)
        url = f"https://www.facebook.com/ads/library/?active_status=all&ad_type=all&country=ALL&q={query}&search_type=keyword_unordered&media_type=all"
        await self.page.goto(url, wait_until="networkidle")
        await self.page.wait_for_timeout(3000)

    async def scroll_ads(self) -> None:
        logger.info(f"Scrolling to load some ads (max 5 scrolls for testing)...")
        last_height = await self.page.evaluate("document.body.scrollHeight")
        scroll_attempts = 0
        max_scrolls = 5
        total_scrolls = 0
        while total_scrolls < max_scrolls:
            await self.page.keyboard.press("End")
            await self.page.wait_for_timeout(2000)
            new_height = await self.page.evaluate("document.body.scrollHeight")
            if new_height == last_height:
                scroll_attempts += 1
                if scroll_attempts >= 3:
                    break
            else:
                scroll_attempts = 0
                last_height = new_height
            total_scrolls += 1
        logger.info(f"Finished scrolling.")

    async def stream_ads(self, target: str) -> AsyncGenerator[Tuple[str, Any], None]:
        try:
            await self.open_meta_ads()
            await self.search_brand(target)
            await self.scroll_ads()
            
            logger.info(f"Extracting ad cards for {target}...")
            ad_cards = await self.page.locator(MetaLocators.AD_CARD).all()
            logger.info(f"Found {len(ad_cards)} potential ad cards on page.")
            
            for card in ad_cards:
                try:
                    html = await card.inner_html()
                    yield html, card
                except Exception as e:
                    logger.warning(f"Failed to extract a card: {e}")
                    continue
        except Exception as e:
            logger.error(f"Error scraping stream for {target}: {e}")
            
    async def screenshot(self, locator: Any, path: str) -> None:
        await locator.screenshot(path=path)

    async def close(self):
        if self.context:
            await self.context.close()
        if self.browser:
            await self.browser.close()
        if self.playwright:
            await self.playwright.stop()
