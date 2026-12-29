# File: scraper/meta_scraper.py

import asyncio
import random
import re
import urllib.parse
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional

from playwright.async_api import async_playwright, Page, TimeoutError as PlaywrightTimeoutError, Locator

from config import settings

CACHE = {}


class MetaAdsScraper:
    """
    A hardened, two-phase scraper for the Meta Ads Library.
    Phase 1 (Recon): Finds the unique advertiser ID.
    Phase 2 (Strike): Uses the ID to construct a direct, pre-filtered URL for surgical extraction.
    """
    BASE_URL = "https://www.facebook.com/ads/library/"

    USER_AGENTS = [
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/135.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/135.0.0.0 Safari/537.36",
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36",
    ]

    TIMEZONE_POOL = [
        "America/New_York",
        "America/Chicago",
        "America/Los_Angeles",
        "Europe/London",
        "Europe/Berlin",
        "Europe/Paris",
        "Asia/Kolkata",
    ]

    SELECTORS = {
        "ad_card": 'div:has(> div > div > span:has-text("Library ID:"))',
        "no_results": 'div:text-is("No ads match your search criteria"), div:text-is("There are no results")',
        "cookie_banner": 'button[data-cookiebanner="accept_button"]',
        "search_input": 'input[placeholder="Search by keyword or advertiser"]',
        "disambiguation_option": lambda name: f'li[id^="pageID:"]:has-text("{name}")',
        "ad_copy": 'div[style*="white-space: pre-wrap;"]',
        "cta_button": 'a[target="_blank"][href^="https://l.facebook.com/l.php"]',
        "start_date": 'span:has-text("Started running on") + span, span:has-text("Started running on")',
    }

    OVERALL_TIMEOUT = settings.OVERALL_TIMEOUT_SECONDS * 1000

    async def run(self, competitor_name: str, country_code: str = "ALL", max_ads: int = 10) -> Dict[str, Any]:
        """Main entry point for the scraper."""
        date_str = datetime.now().strftime("%Y-%m-%d")
        country_clean = (country_code or "ALL").upper().strip()
        cache_key = f"{competitor_name.lower().strip()}_{country_clean}_{date_str}_top{max_ads}_recent_active"

        if cache_key in CACHE and (datetime.now() - CACHE[cache_key]['timestamp']).total_seconds() < 3600:
            print(f"INFO: Returning cached result for '{competitor_name}' in region '{country_clean}'")
            return CACHE[cache_key]['data']

        print(f"INFO: Starting SURGICAL STRIKE scrape for competitor: '{competitor_name}' in region '{country_clean}'")

        try:
            res = await asyncio.wait_for(
                self._scrape_competitor(competitor_name, country_code=country_clean, max_ads=max_ads),
                timeout=self.OVERALL_TIMEOUT / 1000
            )
            CACHE[cache_key] = {"timestamp": datetime.now(), "data": res}
            return res
        except asyncio.TimeoutError:
            error_message = f"Scraping operation for '{competitor_name}' timed out after {self.OVERALL_TIMEOUT / 1000} seconds."
            print(f"ERROR: {error_message}")
            return {"error": error_message}
        except Exception as e:
            error_message = f"An unhandled exception occurred during run: {e}"
            print(f"ERROR: {error_message}")
            return {"error": error_message}

    async def _scrape_competitor(self, competitor_name: str, country_code: str = "ALL", max_ads: int = 10) -> Dict[str, Any]:
        import os
        env = os.environ.get("ENV", "local").lower()

        user_agent = random.choice(self.USER_AGENTS)
        slow_mo = random.randint(40, 90)

        if env == "local":
            timezone_id = "Asia/Kolkata"
        else:
            timezone_id = random.choice(self.TIMEZONE_POOL)

        print(f"INFO (Stealth): ENV={env} UA='{user_agent[50:80]}...' TZ='{timezone_id}' slow_mo={slow_mo}ms")

        launch_kwargs = {
            "headless": settings.HEADLESS,
            "slow_mo": slow_mo,
            "args": ['--disable-blink-features=AutomationControlled', '--no-sandbox']
        }

        if settings.PROXY_SERVER:
            launch_kwargs["proxy"] = {"server": settings.PROXY_SERVER}

        async with async_playwright() as p:
            browser = await p.chromium.launch(**launch_kwargs)
            context = await browser.new_context(
                user_agent=user_agent,
                viewport={'width': 1920, 'height': 1080},
                locale='en-US',
                timezone_id=timezone_id,
                extra_http_headers={'Accept-Language': 'en-US,en;q=0.9'}
            )
            await context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
            page = await context.new_page()

            try:
                advertiser_id = await self._find_advertiser_id(page, competitor_name)
                page_status = "no_ads"

                if advertiser_id:
                    strike_url = self._construct_strike_url(advertiser_id, country_code=country_code)
                    await page.goto(strike_url, wait_until="domcontentloaded", timeout=60000)
                    print("INFO (Strike): Waiting for React to render page ads...")
                    await page.wait_for_timeout(random.randint(3200, 5500))
                    page_status = await self._wait_for_results(page)

                if page_status == "no_ads" and advertiser_id and country_code.upper() != "ALL":
                    print(f"INFO (Strike): No page ads found for '{competitor_name}' in '{country_code}'. Falling back to GLOBAL Page Search...")
                    global_strike_url = self._construct_strike_url(advertiser_id, country_code="ALL")
                    await page.goto(global_strike_url, wait_until="domcontentloaded", timeout=60000)
                    await page.wait_for_timeout(random.randint(3200, 5500))
                    page_status = await self._wait_for_results(page)

                # KEYWORD SEARCH FALLBACK: If Page ID search still returns no ads, search by Keyword (e.g. SRM Institute)
                if page_status == "no_ads":
                    clean_keyword = re.sub(r'\s*\([^)]*\)', '', competitor_name).strip()
                    print(f"INFO (Strike): Page ID search yielded 0 ads for '{competitor_name}'. Falling back to INTERACTIVE KEYWORD search for '{clean_keyword}'...")
                    page_status = await self._execute_keyword_search(page, clean_keyword, country_code=country_code)

                if page_status == "no_ads":
                    analysis = self._analyze_data(competitor_name, [])
                else:
                    raw_ads_data = await self._extract_top_ads(page, count=max_ads)
                    analysis = self._analyze_data(competitor_name, raw_ads_data)

                return analysis

            except Exception as e:
                error_message = f"An error occurred while scraping '{competitor_name}': {e}"
                print(f"ERROR: {error_message}")
                try:
                    sanitized_name = re.sub(r'[\W_]+', '', competitor_name.lower())
                    path = f"error_{sanitized_name}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
                    await page.screenshot(path=path)
                except Exception:
                    pass
                return {"error": str(e)}
            finally:
                await browser.close()
                print(f"INFO: Finished scrape for competitor: '{competitor_name}'")

    async def _find_advertiser_id(self, page: Page, name: str) -> Optional[str]:
        print(f"INFO (Recon): Navigating to find ID for '{name}'")
        await page.goto(self.BASE_URL, wait_until="domcontentloaded", timeout=60000)
        await self._handle_cookie_consent(page)

        print("INFO (Recon): Selecting 'All ads' category...")
        ad_category_dropdown = page.locator('div[role="combobox"]').filter(has_text="Ad category")
        await ad_category_dropdown.first.wait_for(state="visible", timeout=15000)
        await ad_category_dropdown.first.click()

        all_ads_option = page.locator('text="All ads"')
        await all_ads_option.first.wait_for(state="visible", timeout=15000)
        await all_ads_option.first.click()

        search_input = page.locator(self.SELECTORS["search_input"])
        await search_input.first.wait_for(state="visible", timeout=30000)
        await search_input.first.fill(name)

        option_selector = self.SELECTORS["disambiguation_option"](re.escape(name))
        first_option = page.locator(option_selector).first

        try:
            await first_option.wait_for(state="visible", timeout=5000)
            print(f"INFO (Recon): Found exact advertiser option for '{name}', clicking.")
        except PlaywrightTimeoutError:
            any_option = page.locator('li[id^="pageID:"]').first
            try:
                await any_option.wait_for(state="visible", timeout=5000)
                print(f"INFO (Recon): Found top advertiser option, clicking.")
                first_option = any_option
            except PlaywrightTimeoutError:
                print(f"INFO (Recon): No advertiser page found for '{name}'.")
                return None

        async with page.expect_navigation(wait_until="domcontentloaded", timeout=30000):
            await first_option.click()

        final_url = page.url
        print(f"INFO (Recon): Landed on URL: {final_url}")

        match = re.search(r"id=(\d+)", final_url)
        if match:
            advertiser_id = match.group(1)
            print(f"INFO (Recon): Successfully extracted Advertiser ID: {advertiser_id}")
            return advertiser_id
        return None

    async def _execute_keyword_search(self, page: Page, keyword: str, country_code: str = "ALL") -> str:
        base_nav_url = f"{self.BASE_URL}?active_status=active&ad_type=all&country={(country_code or 'ALL').upper().strip()}&is_targeted_country=false&media_type=all"
        print(f"INFO (Strike): Executing interactive keyword search for '{keyword}'...")
        await page.goto(base_nav_url, wait_until="domcontentloaded", timeout=60000)
        await page.wait_for_timeout(2000)
        await self._handle_cookie_consent(page)
        
        try:
            ad_cat = page.locator('div[role="combobox"]').filter(has_text="Ad category").first
            if await ad_cat.is_visible():
                await ad_cat.click()
                await page.wait_for_timeout(1000)
                all_ads = page.locator('text="All ads"').first
                if await all_ads.is_visible():
                    await all_ads.click()
                    await page.wait_for_timeout(1000)
        except Exception:
            pass

        search_input = page.locator(self.SELECTORS["search_input"]).first
        if await search_input.is_visible():
            await search_input.fill(keyword)
            await page.wait_for_timeout(2000)
            await search_input.press("Enter")
            await page.wait_for_timeout(random.randint(4000, 6000))
            return await self._wait_for_results(page)
        return "no_ads"

    def _construct_keyword_strike_url(self, keyword: str, country_code: str = "ALL") -> str:
        query_params = {
            "active_status": "active",
            "ad_type": "all",
            "country": (country_code or "ALL").upper().strip(),
            "is_targeted_country": "false",
            "media_type": "all",
            "q": keyword,
            "search_type": "keyword_unordered",
            "sort_data[direction]": "desc",
            "sort_data[mode]": "total_impressions"
        }
        encoded_params = urllib.parse.urlencode(query_params, doseq=True)
        return f"{self.BASE_URL}?{encoded_params}"

    def _construct_strike_url(self, advertiser_id: str, country_code: str = "ALL") -> str:
        query_params = {
            "view_all_page_id": advertiser_id,
            "active_status": "active",
            "ad_type": "all",
            "country": (country_code or "ALL").upper().strip(),
            "sort_by": "creation_time_asc",
            "media_type": "all",
            "search_type": "page",
        }
        encoded_params = urllib.parse.urlencode(query_params, doseq=True)
        return f"{self.BASE_URL}?{encoded_params}"

    async def _wait_for_results(self, page: Page) -> str:
        card_locator = page.locator('text="See ad details", span:has-text("Library ID:")').first
        no_results_locator = page.locator(
            'div:text-is("No ads match your search criteria"), '
            'div:text-is("There are no results"), '
            'span:has-text("No ads match"), '
            'div:has-text("0 results")'
        ).first

        start_time = asyncio.get_event_loop().time()
        while asyncio.get_event_loop().time() - start_time < 30.0:
            try:
                if await card_locator.is_visible():
                    print("INFO (Strike): Ad results confirmed.")
                    return "ads_found"
                if await no_results_locator.is_visible():
                    print("INFO (Strike): 'No results' message confirmed.")
                    return "no_ads"
            except Exception:
                pass
            await page.wait_for_timeout(1000)

        try:
            if await page.locator(self.SELECTORS["ad_card"]).count() > 0:
                print("INFO (Strike): Fallback ad cards confirmed.")
                return "ads_found"
        except Exception:
            pass

        print("INFO (Strike): Timeout waiting for results — defaulting to no_ads.")
        return "no_ads"

    async def _extract_top_ads(self, page: Page, captured_videos: List[str] = None, count: int = 10) -> List[Dict[str, Any]]:
        buttons = page.locator('text="See ad details"')
        total_found = await buttons.count()
        print(f"INFO (Strike): Found {total_found} ad cards. Extracting top {count}...")

        extracted_ads = []
        for i in range(min(total_found, count)):
            btn = buttons.nth(i)
            card = btn.locator('xpath=ancestor::div[contains(., "Library ID:")][1]')

            raw_text_preview = ""
            try:
                raw_text_preview = await card.inner_text(timeout=3000)
            except Exception:
                pass
            has_video_el = await card.locator('video').count() > 0
            is_video_card = has_video_el or "playing this video" in raw_text_preview.lower() or "trouble with playing" in raw_text_preview.lower()

            per_card_videos: List[str] = []
            if is_video_card:
                def _is_video_response(response) -> bool:
                    url = response.url
                    return (
                        any(ext in url for ext in [".mp4", ".webm", "/video/", "video.f"])
                        and ("fbcdn.net" in url or "facebook.com" in url)
                    )

                try:
                    await card.scroll_into_view_if_needed(timeout=3000)
                    async with page.expect_response(
                        _is_video_response,
                        timeout=4000
                    ) as response_info:
                        await btn.click(timeout=5000)

                    resp = await response_info.value
                    video_url = resp.url
                    per_card_videos.append(video_url)
                    print(f"INFO (PerCardIntercept): Card #{i+1} — deterministic video URL: {video_url[:80]}...")

                except PlaywrightTimeoutError:
                    try:
                        await btn.click(timeout=3000)
                        await page.wait_for_timeout(random.randint(1500, 2500))
                    except Exception:
                        pass
                except Exception as modal_e:
                    print(f"WARN (PerCardIntercept): Card #{i+1} modal error: {modal_e}")
                finally:
                    try:
                        close_btn = page.locator('[aria-label="Close"], [aria-label="close"]').first
                        if await close_btn.is_visible(timeout=2000):
                            await close_btn.click(timeout=3000)
                            await page.wait_for_timeout(random.randint(300, 700))
                        else:
                            await page.keyboard.press('Escape')
                            await page.wait_for_timeout(random.randint(300, 700))
                    except Exception:
                        try:
                            await page.keyboard.press('Escape')
                        except Exception:
                            pass

            ad_data = await self._extract_single_ad_data(
                page, card, i + 1,
                per_card_captured_videos=per_card_videos
            )
            if ad_data:
                extracted_ads.append(ad_data)

        return extracted_ads

    async def _extract_single_ad_data(self, page: Page, card: Locator, index: int, per_card_captured_videos: List[str] = None, captured_videos: List[str] = None, video_card_index: int = 0) -> Optional[Dict[str, Any]]:
        try:
            raw_text = await card.inner_text()
            per_card_captured_videos = per_card_captured_videos or []
            captured_videos = captured_videos or []

            date_match = re.search(r"Started running on\s+([^\n]+)", raw_text)
            start_date = date_match.group(1).strip() if date_match else "N/A"

            copy = "N/A"
            if "Sponsored" in raw_text:
                parts = raw_text.split("Sponsored")
                if len(parts) > 1:
                    after_sponsored = parts[1].strip().split("\n")
                    copy_lines = []
                    for line in after_sponsored:
                        line_s = line.strip()
                        if not line_s: continue
                        if line_s in ["Install Now", "Shop Now", "Learn More", "Apply Now", "Sign Up", "Download"]:
                            break
                        if re.search(r"^[A-Z0-9\.\-]+\.(COM|ORG|NET|CO|IO|APP|SHOP)", line_s, re.I):
                            break
                        copy_lines.append(line_s)
                    copy = " ".join(copy_lines) if copy_lines else "N/A"

            if copy != "N/A":
                copy = re.sub(r"Sorry, we'?re having trouble (with )?playing this video\.?\s*(Learn more)?", "", copy, flags=re.I).strip()

            cta_text = "Learn More"
            cta_match = re.search(
                r"\b(Sign up|Sign Up|Shop now|Shop Now|Learn more|Learn More|Install now|Install Now|"
                r"Download|Apply now|Apply Now|Book now|Book Now|Contact us|Contact Us|"
                r"Send message|Send Message|Get offer|Get Offer|Watch more|Watch More|Subscribe)\b",
                raw_text
            )
            if cta_match:
                cta_text = cta_match.group(1).strip()
            elif "Visit Instagram" in raw_text:
                cta_text = "Visit Instagram Profile"
            elif "Visit Facebook" in raw_text:
                cta_text = "Visit Facebook Profile"

            landing_page = "N/A"
            links = card.locator('a')
            l_count = await links.count()
            for k in range(l_count):
                href = await links.nth(k).get_attribute('href')
                if href and ("l.facebook.com" in href or (href.startswith("http") and "facebook.com/ads/library" not in href)):
                    if "facebook.com/help" in href or "facebook.com/policies" in href:
                        continue
                    landing_page = href
                    if "l.facebook.com" in href:
                        break

            platforms = []
            non_url_lines = [l for l in raw_text.splitlines() if "http" not in l and "www." not in l]
            non_url_text = "\n".join(non_url_lines)
            platform_match = re.search(r"Platforms?\s*[:\n]\s*([^\n]+)", non_url_text, re.I)
            if platform_match:
                raw_platforms = platform_match.group(1).strip()
                platforms = [p.strip() for p in re.split(r"[,·|\s]+", raw_platforms) if p.strip() and len(p.strip()) > 2]
            if not platforms:
                for kw in ["Facebook", "Instagram", "Messenger", "Audience Network"]:
                    if kw in non_url_text:
                        platforms.append(kw)
            platforms = list(dict.fromkeys(platforms))

            days_running = None
            if start_date != "N/A":
                try:
                    dt = datetime.strptime(start_date, "%d %b %Y")
                    days_running = (datetime.now() - dt).days
                except Exception:
                    pass

            hook_style = self._classify_hook_style(copy)
            offer_structure = self._classify_offer_structure(copy)

            media_type = "image"
            has_video_tag = await card.locator('video').count() > 0
            if has_video_tag or "playing this video" in raw_text.lower() or "trouble with playing" in raw_text.lower():
                media_type = "video"

            ad_creative_urls = []

            if media_type == "video":
                try:
                    await card.scroll_into_view_if_needed(timeout=3000)
                    await page.wait_for_timeout(random.randint(1200, 2200))
                except Exception:
                    pass

            videos = card.locator('video')
            v_count = await videos.count()
            for v in range(v_count):
                v_src = await videos.nth(v).get_attribute('src')
                v_poster = await videos.nth(v).get_attribute('poster')
                if v_src and not v_src.startswith("blob:") and v_src not in ad_creative_urls:
                    ad_creative_urls.append(v_src)
                if v_poster and v_poster not in ad_creative_urls:
                    ad_creative_urls.append(v_poster)

            if media_type == "video" and not any("video" in u or ".mp4" in u for u in ad_creative_urls):
                if per_card_captured_videos:
                    intercepted_url = per_card_captured_videos[0]
                    ad_creative_urls.insert(0, intercepted_url)
                elif captured_videos and video_card_index < len(captured_videos):
                    intercepted_url = captured_videos[video_card_index]
                    ad_creative_urls.insert(0, intercepted_url)

            style_els = card.locator('*[style*="background-image"]')
            s_count = await style_els.count()
            for s in range(s_count):
                style_attr = await style_els.nth(s).get_attribute('style')
                if style_attr:
                    bg_match = re.search(r'url\((?:["\']?)(https?://[^"\')]+)(?:["\']?)\)', style_attr)
                    if bg_match:
                        bg_url = bg_match.group(1).replace("&amp;", "&")
                        if all(x not in bg_url for x in ["_s60x60_", "t1.6435-1", "p50x50", "fbcdn.net/rsrc.php"]):
                            if bg_url not in ad_creative_urls:
                                ad_creative_urls.append(bg_url)

            svg_imgs = card.locator('image')
            svg_count = await svg_imgs.count()
            for sg in range(svg_count):
                href = await svg_imgs.nth(sg).get_attribute('xlink:href') or await svg_imgs.nth(sg).get_attribute('href')
                if href and href.startswith("http"):
                    if all(x not in href for x in ["_s60x60_", "t1.6435-1", "p50x50", "fbcdn.net/rsrc.php"]):
                        if href not in ad_creative_urls:
                            ad_creative_urls.append(href)

            imgs = card.locator('img')
            img_count = await imgs.count()
            for m in range(img_count):
                src = await imgs.nth(m).get_attribute('src')
                if src and src.startswith("http"):
                    if all(x not in src for x in ["_s60x60_", "t1.6435-1", "p50x50", "fbcdn.net/rsrc.php"]):
                        if src not in ad_creative_urls:
                            ad_creative_urls.append(src)

            if not ad_creative_urls and media_type == "video":
                for m in range(img_count):
                    src = await imgs.nth(m).get_attribute('src')
                    if src and src.startswith("http") and "_s60x60_" not in src and "p50x50" not in src:
                        ad_creative_urls.append(src)
                        break

            primary_creative_url = ad_creative_urls[0] if ad_creative_urls else landing_page

            return {
                "start_date": start_date,
                "days_running": days_running,
                "copy": copy,
                "hook_style": hook_style,
                "cta_text": cta_text,
                "offer_structure": offer_structure,
                "platforms": platforms,
                "landing_page": landing_page,
                "ad_creative_url": primary_creative_url,
                "ad_creative_urls": ad_creative_urls,
                "media_type": media_type,
            }
        except Exception as e:
            print(f"WARN: Could not extract ad card #{index}. Reason: {e}")
            return None

    async def _handle_cookie_consent(self, page: Page):
        try:
            await page.locator(self.SELECTORS["cookie_banner"]).click(timeout=7000)
            print("INFO: Handled cookie consent banner.")
        except PlaywrightTimeoutError:
            print("INFO: No cookie banner found.")

    def _classify_hook_style(self, copy: str) -> str:
        if not copy or copy == "N/A":
            return "Direct Value Proposition"
        c = copy.lower()
        first_sentence = copy.split(".")[0].split("\n")[0]
        if "?" in first_sentence:
            return "Question / Problem-Centric"
        if any(w in c for w in ["%", "off", "free", "discount", "save", "code", "deal", "sale", "limited time"]):
            return "Offer / Promotion Lead"
        if any(w in c for w in ["review", "love", "testimonial", "rated", "customer", "people", "⭐", "5-star"]):
            return "Social Proof / Testimonial"
        if any(w in c for w in ["stop", "secret", "don't", "why", "truth", "never", "mistake", "hacks"]):
            return "Pattern Interrupt / Curiosity"
        if any(w in c for w in ["how i", "my story", "journey", "when you", "realize", "ever felt"]):
            return "Storytelling / Emotional"
        return "Direct Value Proposition"

    def _classify_offer_structure(self, copy: str) -> str:
        if not copy or copy == "N/A":
            return "Direct Brand / Product Value (No Explicit Discount)"
        c = copy.lower()
        if any(w in c for w in ["free trial", "try for free", "7-day", "14-day", "30-day"]):
            return "Free Trial"
        if any(w in c for w in ["free shipping", "free delivery"]):
            return "Free Shipping"
        if any(w in c for w in ["bogo", "buy 1 get 1", "buy one get one", "bundle"]):
            return "BOGO / Bundle Deal"
        if re.search(r"\b\d+%\s*off\b", c) or any(w in c for w in ["discount", "save ", "sale", "promo"]):
            return "Percentage / Monetary Discount"
        if any(w in c for w in ["app", "download", "install", "free access"]):
            return "Free App / Digital Access"
        return "Direct Brand / Product Value (No Explicit Discount)"

    def _analyze_data(self, name: str, ads_data: List[Dict[str, Any]]) -> Dict[str, Any]:
        if not ads_data:
            return { "competitor_name": name, "total_ads_found": 0, "summary": f"No active ads found for '{name}' matching the criteria.", "top_ads": [], "ads": []}

        top_ads = [
            {
                "rank": i + 1,
                "started_running_on": ad.get('start_date', 'N/A'),
                "days_running": ad.get('days_running'),
                "ad_copy": ad.get('copy', 'N/A').strip() if ad.get('copy') else 'N/A',
                "hook_style": ad.get('hook_style') or 'Direct Value Proposition',
                "cta_text": ad.get('cta_text') or 'Learn More',
                "offer_structure": ad.get('offer_structure') or 'Direct Brand / Product Value (No Explicit Discount)',
                "platforms": ad.get('platforms') or [],
                "landing_page": ad.get('landing_page') or 'N/A',
                "ad_creative_url": ad.get('ad_creative_url') or 'N/A',
                "ad_creative_urls": ad.get('ad_creative_urls') or [],
                "media_type": ad.get('media_type') or 'image',
                # Also include normalized fields for API compatibility
                "competitor_name": name,
                "ad_id": str(i + 1),
                "primary_text": ad.get('copy', 'N/A').strip() if ad.get('copy') else 'N/A',
                "headline": f"{name} Active Ad",
                "description": f"Active for {ad.get('days_running') or 1} days",
                "format": ad.get('media_type') or 'image',
                "run_days": ad.get('days_running') or 1,
                "first_seen": ad.get('start_date', 'N/A'),
                "cta_button_text": ad.get('cta_text') or 'Learn More',
                "permanent_url": ad.get('ad_creative_url') or 'N/A',
                "original_url": ad.get('ad_creative_url') or 'N/A',
                "ad_rank": i + 1
            } for i, ad in enumerate(ads_data)
        ]

        return {
            "competitor_name": name,
            "total_ads_extracted": len(ads_data),
            "summary": f"Successfully extracted top {len(ads_data)} most recent, active ads.",
            "top_ads": top_ads,
            "ads": top_ads
        }
