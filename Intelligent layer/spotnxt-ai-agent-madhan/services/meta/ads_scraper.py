# File: services/ads_scraper.py

import asyncio
import re
import urllib.parse
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional

from playwright.async_api import async_playwright, Page, TimeoutError as PlaywrightTimeoutError, Locator

# A simple in-memory cache to avoid re-scraping the same competitor in a short period.
CACHE = {}


class MetaAdsScraper:
    """
    A hardened, two-phase scraper for the Meta Ads Library.
    Phase 1 (Recon): Finds the unique advertiser ID.
    Phase 2 (Strike): Uses the ID to construct a direct, pre-filtered URL for surgical extraction.
    """
    BASE_URL = "https://www.facebook.com/ads/library/"
    USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"

    SELECTORS = {
        "ad_card": 'div[data-testid="ad-library-card-container"]',
        "no_results": 'div:text-is("No ads match your search criteria"), div:text-is("There are no results")',
        "cookie_banner": 'button[data-cookiebanner="accept_button"]',
        "search_input": 'input[placeholder="Search by keyword or advertiser"]',
        "disambiguation_option": lambda name: f'div[role="listbox"] div[role="option"]:has-text("{name}")',
        "ad_copy": 'div[data-testid="card-body"]',
        "cta_button": 'a[data-testid="call-to-action-button"]',
        "start_date": 'span:has-text("Started running on") + span',
    }
    
    OVERALL_TIMEOUT = 120 * 1000  # 2 minutes total per competitor

    async def run(self, competitor_name: str) -> Dict[str, Any]:
        """Main entry point for the scraper."""
        date_str = datetime.now().strftime("%Y-%m-%d")
        cache_key = f"{competitor_name.lower().strip()}_{date_str}_top5_recent_active_IN_en"
        
        if cache_key in CACHE and (datetime.now() - CACHE[cache_key]['timestamp']).total_seconds() < 3600:
            print(f"INFO: Returning cached result for '{competitor_name}'")
            return CACHE[cache_key]['data']

        print(f"INFO: Starting SURGICAL STRIKE scrape for competitor: '{competitor_name}'")
        
        try:
            return await asyncio.wait_for(self._scrape_competitor(competitor_name), timeout=self.OVERALL_TIMEOUT / 1000)
        except asyncio.TimeoutError:
            error_message = f"Scraping operation for '{competitor_name}' timed out after {self.OVERALL_TIMEOUT / 1000} seconds."
            print(f"ERROR: {error_message}")
            return {"error": error_message}
        except Exception as e:
            error_message = f"An unhandled exception occurred during run: {e}"
            print(f"ERROR: {error_message}")
            return {"error": error_message}

    async def _scrape_competitor(self, competitor_name: str) -> Dict[str, Any]:
        async with async_playwright() as p:
            browser = await p.chromium.launch(
                headless=True,
                slow_mo=50,
                args=['--disable-blink-features=AutomationControlled', '--no-sandbox']
            )
            context = await browser.new_context(
                user_agent=self.USER_AGENT,
                viewport={'width': 1920, 'height': 1080},
                locale='en-US',
                timezone_id='Asia/Kolkata',
                extra_http_headers={'Accept-Language': 'en-US,en;q=0.9'}
            )
            await context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
            page = await context.new_page()

            try:
                advertiser_id = await self._find_advertiser_id(page, competitor_name)
                if not advertiser_id:
                    # If ID isn't found, analyze with empty data to report "no ads found"
                    return self._analyze_data(competitor_name, [])

                strike_url = self._construct_strike_url(advertiser_id)
                await page.goto(strike_url, wait_until="domcontentloaded", timeout=60000)
                
                page_status = await self._wait_for_results(page)

                if page_status == "no_ads":
                    analysis = self._analyze_data(competitor_name, [])
                else: # "ads_found"
                    raw_ads_data = await self._extract_top_ads(page, count=5)
                    analysis = self._analyze_data(competitor_name, raw_ads_data)
                
                return analysis

            except Exception as e:
                error_message = f"An error occurred while scraping '{competitor_name}': {e}"
                print(f"ERROR: {error_message}")
                try:
                    sanitized_name = re.sub(r'[\W_]+', '', competitor_name.lower())
                    path = f"error_{sanitized_name}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
                    await page.screenshot(path=path)
                    print(f"INFO: Saved screenshot of the error page to: {path}")
                except Exception as screenshot_e:
                    print(f"ERROR: Could not save screenshot: {screenshot_e}")
                return {"error": str(e)}
            finally:
                await browser.close()
                print(f"INFO: Finished scrape for competitor: '{competitor_name}'")

    # ==============================================================================
    # === PHASE 1: RECONNAISSANCE & URL CONSTRUCTION
    # ==============================================================================

    async def _find_advertiser_id(self, page: Page, name: str) -> Optional[str]:
        print(f"INFO (Recon): Navigating to find ID for '{name}'")
        await page.goto(self.BASE_URL, wait_until="domcontentloaded", timeout=60000)
        
        await self._handle_cookie_consent(page)
        
        search_input = page.locator(self.SELECTORS["search_input"])
        await search_input.wait_for(state="visible", timeout=30000)
        await search_input.fill(name)

        option_selector = self.SELECTORS["disambiguation_option"](re.escape(name))
        first_option = page.locator(option_selector).first
        await first_option.wait_for(state="visible", timeout=15000)
        
        print(f"INFO (Recon): Found advertiser option, clicking to reveal ID.")
        async with page.expect_navigation(wait_until="domcontentloaded", timeout=30000):
            await first_option.click()

        final_url = page.url
        print(f"INFO (Recon): Landed on URL: {final_url}")
        
        match = re.search(r"id=(\d+)", final_url)
        if match:
            advertiser_id = match.group(1)
            print(f"INFO (Recon): Successfully extracted Advertiser ID: {advertiser_id}")
            return advertiser_id
        print("WARN (Recon): Could not extract advertiser ID from URL.")
        return None

    def _construct_strike_url(self, advertiser_id: str) -> str:
        today = datetime.now()
        fifteen_days_ago = today - timedelta(days=15)
        
        query_params = {
            "id": advertiser_id,
            "active_status": "active",
            "country": "IN",
            "start_date[min]": fifteen_days_ago.strftime("%Y-%m-%d"),
            "start_date[max]": today.strftime("%Y-%m-%d"),
            "sort_by": "creation_time_desc",
            "media_type": "all",
            "search_type": "page",
        }
        encoded_params = urllib.parse.urlencode(query_params, doseq=True)
        return f"{self.BASE_URL}?{encoded_params}"

    # ==============================================================================
    # === PHASE 2: SURGICAL STRIKE & EXTRACTION
    # ==============================================================================

    async def _wait_for_results(self, page: Page) -> str:
        unified_selector = f'{self.SELECTORS["ad_card"]}, {self.SELECTORS["no_results"]}'
        print("INFO (Strike): Waiting for ad results on direct URL...")
        try:
            visible_element = page.locator(unified_selector).first
            await visible_element.wait_for(state="visible", timeout=45000)
            
            if await page.locator(self.SELECTORS["no_results"]).count() > 0:
                print("INFO (Strike): 'No results' message confirmed.")
                return "no_ads"
            
            print("INFO (Strike): Ad results confirmed.")
            return "ads_found"
        except PlaywrightTimeoutError:
            raise PlaywrightTimeoutError("Neither ad results nor 'no ads' message appeared on the strike URL.")

    async def _extract_top_ads(self, page: Page, count: int) -> List[Dict[str, Any]]:
        print(f"INFO (Strike): Extracting top {count} ads...")
        await page.locator(self.SELECTORS["ad_card"]).first.wait_for(state="visible", timeout=15000)
        ad_cards = await page.locator(self.SELECTORS["ad_card"]).all()
        
        tasks = [self._extract_single_ad_data(card, i + 1) for i, card in enumerate(ad_cards[:count])]
        results = await asyncio.gather(*tasks)
        return [res for res in results if res]

    async def _extract_single_ad_data(self, card: Locator, index: int) -> Optional[Dict[str, Any]]:
        try:
            await card.locator(self.SELECTORS["ad_copy"]).first.wait_for(state="visible", timeout=5000)
            return {
                "start_date": await self._get_text(card.locator(self.SELECTORS["start_date"])),
                "copy": await self._get_text(card.locator(self.SELECTORS["ad_copy"])),
                "landing_page": await self._get_attribute(card.locator(self.SELECTORS["cta_button"]), 'href'),
            }
        except Exception as e:
            print(f"WARN: Could not fully extract ad card #{index}. Reason: {e}")
            return None

    # ==============================================================================
    # === UTILITY & ANALYSIS METHODS
    # ==============================================================================
    
    async def _handle_cookie_consent(self, page: Page):
        """Checks for and handles the cookie consent banner if it appears."""
        try:
            await page.locator(self.SELECTORS["cookie_banner"]).click(timeout=7000)
            print("INFO: Handled cookie consent banner.")
        except PlaywrightTimeoutError:
            print("INFO: No cookie banner found.")

    async def _get_text(self, locator: Locator) -> Optional[str]:
        try: return await locator.first.inner_text(timeout=2000)
        except PlaywrightTimeoutError: return None

    async def _get_attribute(self, locator: Locator, attr: str) -> Optional[str]:
        try: return await locator.first.get_attribute(attr, timeout=2000)
        except PlaywrightTimeoutError: return None

    def _analyze_data(self, name: str, ads_data: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Analyzes the extracted ad data."""
        if not ads_data:
            return { "competitor_name": name, "total_ads_found": 0, "summary": f"No active ads found for '{name}' matching the criteria."}

        return {
            "competitor_name": name,
            "total_ads_extracted": len(ads_data),
            "summary": f"Successfully extracted top {len(ads_data)} most recent, active ads.",
            "top_ads": [
                {
                    "rank": i + 1,
                    "started_running_on": ad.get('start_date', 'N/A'),
                    "copy": ad.get('copy', 'N/A').strip() if ad.get('copy') else 'N/A',
                    "landing_page": ad.get('landing_page', 'N/A')
                } for i, ad in enumerate(ads_data)
            ]
        }