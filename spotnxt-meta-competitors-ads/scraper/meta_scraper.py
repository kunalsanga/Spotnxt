# File: scraper/meta_scraper.py

import asyncio
import base64
import hashlib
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

    # Pre-cached advertiser page IDs for well-known brands.
    # Avoids the slow Recon Phase entirely for these competitors.
    # Add new entries here when a brand's page ID is confirmed stable.
    KNOWN_PAGE_IDS: Dict[str, str] = {
        "coursera":  "702410293168429",
        "byjus":     "100858346620905",
        "swiggy":    "140929419395287",
        "udemy":     "213313828685",
        "amazon":    "176017019055",
        "flipkart":  "102280516474680",
        "zomato":    "190096954359398",
        "unacademy": "1619786611641948",
        # Lending brands
        "kreditbee":  "106760462818498",
        "moneyview":  "103762270812537",
        "navi":       "109847282884934",
        "fibe":       "104852392034106",
        "kissht":     "111363374401638",
        "cashe":      "106324136195840",
        "stashfin":   "109837942891452",
        "lendingkart": "508298524681957",
        "increed":    "143027982486067",
        "loantap":    "105510935498739",
        # IIFL Finance / Tata Capital competitors (page IDs verified against
        # the live Meta Ad Library; keys are lowercased brand display names)
        "muthoot finance": "266556213460081",   # ads run via "The Muthoot Group"
        "manappuram finance": "189930561410127",
        "muthoot fincorp": "100539832725517",   # ads via "Muthoot FinCorp ONE"
        "bajaj housing finance": "106889874092628",
        "rupeek": "793835664054472",
        "bajaj finserv": "139731946049246",
        "piramal finance": "288283578284787",
        "smfg india credit": "901296799967512",
        "aditya birla finance": "1755527671326923",  # ads via ABC housing page
    }

    async def run(self, competitor_name: str, country_code: str = "ALL", max_ads: int = 10, bypass_cache: bool = False) -> Dict[str, Any]:
        """Main entry point for the scraper."""
        date_str = datetime.now().strftime("%Y-%m-%d")
        country_clean = (country_code or "ALL").upper().strip()
        cache_key = f"{competitor_name.lower().strip()}_{country_clean}_{date_str}_top{max_ads}_recent_active"

        if bypass_cache and cache_key in CACHE:
            CACHE.pop(cache_key, None)

        if not bypass_cache and cache_key in CACHE and (datetime.now() - CACHE[cache_key]['timestamp']).total_seconds() < 3600:
            cached_data = CACHE[cache_key]['data']
            if cached_data and (cached_data.get('ads_count', 0) > 0 or len(cached_data.get('ads', [])) > 0):
                print(f"INFO: Returning cached result for '{competitor_name}' in region '{country_clean}'")
                return cached_data

        print(f"INFO: Starting SURGICAL STRIKE scrape for competitor: '{competitor_name}' in region '{country_clean}'")

        timeout_sec = float(getattr(settings, "OVERALL_TIMEOUT_SECONDS", 300))
        try:
            res = await asyncio.wait_for(
                self._scrape_competitor(competitor_name, country_code=country_clean, max_ads=max_ads),
                timeout=timeout_sec
            )
            if res and (res.get("ads_count", 0) > 0 or len(res.get("ads", [])) > 0):
                CACHE[cache_key] = {"timestamp": datetime.now(), "data": res}
            return res
        except asyncio.TimeoutError:
            error_message = f"Scraping operation for '{competitor_name}' timed out after {timeout_sec} seconds."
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
                # Fast path: use pre-cached page ID to skip the slow Recon phase entirely.
                known_id = self.KNOWN_PAGE_IDS.get(competitor_name.lower().strip())
                if known_id:
                    print(f"INFO (Recon): Using known cached page ID '{known_id}' for '{competitor_name}' — skipping Recon phase.")
                    advertiser_id = known_id
                else:
                    try:
                        advertiser_id = await self._find_advertiser_id(page, competitor_name)
                    except Exception as recon_err:
                        print(f"WARNING (Recon): Recon Phase 1 encountered timeout/error for '{competitor_name}' ({recon_err}). Falling back directly to Keyword Search...")
                        advertiser_id = None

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

                if page_status == "no_ads":
                    raw_ads_data = []
                else:
                    raw_ads_data = await self._extract_top_ads(page, competitor_name=competitor_name, count=max_ads, is_keyword_search=False)

                # KEYWORD SEARCH FALLBACK: If Page ID search yielded 0 ads or page_status was no_ads, search by Keyword (e.g. playschool)
                if not raw_ads_data:
                    clean_keyword = re.sub(r'\s*\([^)]*\)', '', competitor_name).strip()
                    print(f"INFO (Strike): Page ID search yielded 0 ads for '{competitor_name}'. Falling back to KEYWORD search for '{clean_keyword}'...")
                    page_status = await self._execute_keyword_search(page, clean_keyword, country_code=country_code)
                    if page_status != "no_ads":
                        raw_ads_data = await self._extract_top_ads(page, competitor_name=competitor_name, count=max_ads, is_keyword_search=True)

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

    def _extract_brand_tokens(self, name: str) -> set:
        clean_name = name.lower().replace("'", "").replace("’", "")
        words = re.findall(r'\b[a-zA-Z0-9]{3,}\b', clean_name)
        stop_words = {"institute", "technology", "college", "university", "company", "limited", "pvt", "ltd", "inc", "group", "education", "online", "services", "the", "and", "for"}
        tokens = set(words) - stop_words
        stems = set(tokens if tokens else set(words))
        for t in list(stems):
            if len(t) >= 4:
                stems.add(t[:4])
        return stems

    async def _find_advertiser_id(self, page: Page, name: str) -> Optional[str]:
        print(f"INFO (Recon): Navigating to find ID for '{name}'")
        await page.goto(self.BASE_URL, wait_until="domcontentloaded", timeout=60000)
        await self._handle_cookie_consent(page)

        print("INFO (Recon): Selecting 'All ads' category...")
        try:
            category_locators = [
                page.locator('div[role="combobox"]').filter(has_text=re.compile(r"Ad category", re.I)),
                page.locator('div:has-text("Ad category")').filter(has_text=re.compile(r"Ad category", re.I)),
                page.locator('span:has-text("Ad category")'),
                page.locator('[role="button"]:has-text("Category")')
            ]
            clicked_cat = False
            for cat_loc in category_locators:
                if await cat_loc.count() > 0:
                    try:
                        await cat_loc.first.wait_for(state="visible", timeout=4000)
                        await cat_loc.first.click()
                        clicked_cat = True
                        break
                    except Exception:
                        continue

            if not clicked_cat:
                try:
                    fallback_combobox = page.locator('div[role="combobox"]').first
                    if await fallback_combobox.is_visible(timeout=2500):
                        await fallback_combobox.click(timeout=2500)
                except Exception:
                    pass

            all_ads_option = page.locator('text="All ads"').first
            try:
                if await all_ads_option.is_visible(timeout=2500):
                    await all_ads_option.click(timeout=2500)
            except Exception:
                pass
        except Exception as cat_err:
            print(f"WARNING (Recon): Could not explicitly set 'All ads' category ({cat_err}). Continuing search directly...")

        search_input = page.locator(self.SELECTORS["search_input"])
        await search_input.first.wait_for(state="visible", timeout=10000)
        await search_input.first.fill(name)
        await page.wait_for_timeout(2000)

        target_tokens = self._extract_brand_tokens(name)
        options_locator = page.locator('li[id^="pageID:"]')
        best_option = None
        best_score = 0

        try:
            await options_locator.first.wait_for(state="visible", timeout=5000)
            count = await options_locator.count()
            for i in range(min(count, 5)):
                opt = options_locator.nth(i)
                opt_text = await opt.inner_text()
                clean_opt_text = opt_text.lower().replace("'", "").replace("’", "")
                opt_tokens = set(re.findall(r'\b[a-zA-Z0-9]{3,}\b', clean_opt_text))
                opt_stems = set(opt_tokens)
                for t in list(opt_tokens):
                    if len(t) >= 4:
                        opt_stems.add(t[:4])

                overlap = len(target_tokens.intersection(opt_stems))
                print(f"INFO (Recon): Candidate '{opt_text.strip()}' token match score: {overlap}")
                if overlap > best_score:
                    best_score = overlap
                    best_option = opt

            if best_option and best_score >= 1:
                first_option = best_option
                print(f"INFO (Recon): Selected validated advertiser page option with token score {best_score}.")
            else:
                print(f"INFO (Recon): No candidate option matched brand tokens for '{name}' (Score < 1). Skipping direct page ID lock.")
                return None
        except PlaywrightTimeoutError:
            print(f"INFO (Recon): No advertiser page dropdown options found for '{name}'.")
            return None

        try:
            await first_option.click(timeout=5000)
            # Poll for React SPA URL update (max 5s)
            start_clk = asyncio.get_event_loop().time()
            while asyncio.get_event_loop().time() - start_clk < 5.0:
                if "id=" in page.url or "view_all_page_id=" in page.url:
                    break
                await page.wait_for_timeout(300)
        except Exception as clk_e:
            print(f"INFO (Recon): Dropdown click transition note: {clk_e}")

        final_url = page.url
        print(f"INFO (Recon): Landed on URL: {final_url}")

        match = re.search(r"id=(\d+)", final_url)
        if match:
            advertiser_id = match.group(1)
            print(f"INFO (Recon): Successfully extracted Advertiser ID: {advertiser_id}")
            return advertiser_id
        return None

    async def _execute_keyword_search(self, page: Page, keyword: str, country_code: str = "ALL") -> str:
        strike_url = self._construct_keyword_strike_url(keyword, country_code=country_code)
        print(f"INFO (Strike): Navigating directly to KEYWORD search URL: {strike_url[:120]}...")
        await page.goto(strike_url, wait_until="domcontentloaded", timeout=60000)
        await page.wait_for_timeout(random.randint(3500, 5500))
        return await self._wait_for_results(page)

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
        print("INFO (Strike): Polling for React ad cards or no-results banner...")
        card_locator = page.locator('text="See ad details", span:has-text("Library ID:")').first
        no_results_locator = page.locator(
            'div:text-is("No ads match your search criteria"), '
            'span:text-is("No ads match your search criteria"), '
            'div:text-is("There are no results"), '
            'div:text-is("0 results"), '
            'span:text-is("0 results")'
        ).first

        start_time = asyncio.get_event_loop().time()
        while asyncio.get_event_loop().time() - start_time < 12.0:
            try:
                if await card_locator.is_visible():
                    print("INFO (Strike): Ad results confirmed (found ad card).")
                    return "ads_found"
                if await no_results_locator.is_visible():
                    print("INFO (Strike): 'No results' banner confirmed.")
                    return "no_ads"
            except Exception:
                pass
            await page.wait_for_timeout(400)

        try:
            see_details_count = await page.locator('text="See ad details"').count()
            if see_details_count > 0:
                print(f"INFO (Strike): Fallback ad cards confirmed ({see_details_count} cards found).")
                return "ads_found"
        except Exception:
            pass

        print("INFO (Strike): Timeout or no ad cards rendered — returning no_ads.")
        return "no_ads"

    async def _extract_top_ads(self, page: Page, competitor_name: str = "", captured_videos: List[str] = None, count: int = 10, is_keyword_search: bool = False) -> List[Dict[str, Any]]:
        buttons = page.locator('text="See ad details"')
        total_found = await buttons.count()
        print(f"INFO (Strike): Found {total_found} ad cards. Extracting top {count}...")

        extracted_ads = []
        for i in range(min(total_found, count)):
            try:
                btn = buttons.nth(i)
                try:
                    await btn.scroll_into_view_if_needed(timeout=1000)
                except Exception:
                    pass

                card = btn.locator('xpath=ancestor::div[contains(., "Library ID:")][1]')

                async def _extract_single_bounded_card(card_loc: Locator, index: int) -> Optional[Dict[str, Any]]:
                    raw_text_preview = ""
                    try:
                        raw_text_preview = await card_loc.inner_text(timeout=2000)
                    except Exception:
                        pass

                    has_video_el = await card_loc.locator('video').count() > 0
                    is_video_card = has_video_el or "playing this video" in raw_text_preview.lower() or "trouble with playing" in raw_text_preview.lower()

                    per_card_videos: List[str] = []
                    if is_video_card:
                        try:
                            video_src = await card_loc.locator('video').first.get_attribute('src', timeout=1000)
                            if video_src and any(ext in video_src for ext in [".mp4", ".webm", "/video/", "video.f"]):
                                per_card_videos.append(video_src)
                        except Exception:
                            pass

                        if not per_card_videos:
                            def _is_video_response(response) -> bool:
                                url = response.url
                                return (
                                    any(ext in url for ext in [".mp4", ".webm", "/video/", "video.f"])
                                    and ("fbcdn.net" in url or "facebook.com" in url)
                                )

                            try:
                                async with page.expect_response(_is_video_response, timeout=1500) as response_info:
                                    await btn.click(timeout=1500)
                                resp = await response_info.value
                                per_card_videos.append(resp.url)
                                print(f"INFO (PerCardIntercept): Card #{index} — deterministic video URL: {resp.url[:80]}...")
                            except Exception:
                                pass
                            finally:
                                try:
                                    await page.keyboard.press('Escape')
                                except Exception:
                                    pass

                    return await self._extract_single_ad_data(
                        page, card_loc, index,
                        per_card_captured_videos=per_card_videos
                    )

                try:
                    ad_data = await asyncio.wait_for(_extract_single_bounded_card(card, i + 1), timeout=6.0)
                except Exception as card_t_err:
                    print(f"WARN (Strike): Card #{i+1} timed out or unmounted ({card_t_err}). Skipping...")
                    continue

                if ad_data:
                    card_page_name = ad_data.get("page_name", "")
                    if competitor_name and card_page_name and card_page_name != "Unknown" and not is_keyword_search:
                        target_tokens = self._extract_brand_tokens(competitor_name)
                        raw_copy = (ad_data.get("ad_copy") or "").lower()
                        full_text = f"{card_page_name.lower()} {raw_copy}"

                        matched = False
                        for tok in target_tokens:
                            if tok in full_text or (len(tok) >= 4 and tok[:4] in full_text):
                                matched = True
                                break

                        if not matched:
                            print(f"INFO (Strike): Discarded off-topic ad from '{card_page_name}' (no matching brand tokens for '{competitor_name}')")
                            continue
                    extracted_ads.append(ad_data)
            except Exception as outer_card_err:
                print(f"WARN (Strike): Card #{i+1} outer error ({outer_card_err}). Skipping...")
                continue

        return extracted_ads

    async def _extract_single_ad_data(self, page: Page, card: Locator, index: int, per_card_captured_videos: List[str] = None, captured_videos: List[str] = None, video_card_index: int = 0) -> Optional[Dict[str, Any]]:
        try:
            raw_text = await card.inner_text()
            per_card_captured_videos = per_card_captured_videos or []
            captured_videos = captured_videos or []

            lib_id_match = re.search(r"Library ID:\s*(\d+)", raw_text)
            library_id = lib_id_match.group(1).strip() if lib_id_match else None

            date_match = re.search(r"Started running on\s+([^\n]+)", raw_text)
            start_date = date_match.group(1).strip() if date_match else "N/A"

            page_name = "Unknown"
            copy = "N/A"
            if "Sponsored" in raw_text:
                parts = raw_text.split("Sponsored")
                before_lines = [l.strip() for l in parts[0].split("\n") if l.strip() and "Library ID:" not in l and "Active" not in l and "Inactive" not in l]
                if before_lines:
                    page_name = before_lines[-1]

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

            # Find best static image/poster URL for Vision AI inspection
            thumbnail_url = None
            for url in ad_creative_urls:
                url_lower = url.lower()
                if not any(ext in url_lower for ext in [".mp4", ".webm", "/video/", "video.f"]):
                    thumbnail_url = url
                    break
            if not thumbnail_url:
                thumbnail_url = primary_creative_url

            # Capture browser-rendered visual keyframe frame screenshot directly from viewport
            card_visual_frame = None
            try:
                await card.scroll_into_view_if_needed(timeout=2000)
                await page.wait_for_timeout(300)
                frame_bytes = await card.screenshot(type="jpeg", quality=75, timeout=3000)
                if frame_bytes:
                    b64_str = base64.b64encode(frame_bytes).decode("utf-8")
                    card_visual_frame = f"data:image/jpeg;base64,{b64_str}"
            except Exception as shot_e:
                print(f"WARN (FrameCapture): Card #{index} viewport frame screenshot skipped: {shot_e}")

            # Filter all static image / poster frame URLs as extracted keyframes
            image_frames = [
                u for u in ad_creative_urls
                if not any(ext in u.lower() for ext in [".mp4", ".webm", "/video/", "video.f"])
            ]
            if card_visual_frame:
                image_frames.insert(0, card_visual_frame)

            if not image_frames and thumbnail_url and thumbnail_url != landing_page:
                image_frames = [thumbnail_url]

            if card_visual_frame and (not thumbnail_url or thumbnail_url == landing_page):
                thumbnail_url = card_visual_frame

            return {
                "library_id": library_id,
                "page_name": page_name,
                "start_date": start_date,
                "days_running": days_running,
                "copy": copy,
                "hook_style": hook_style,
                "cta_text": cta_text,
                "offer_structure": offer_structure,
                "platforms": platforms,
                "landing_page": landing_page,
                "ad_creative_url": primary_creative_url,
                "thumbnail_url": thumbnail_url,
                "extracted_frames": image_frames,
                "transcript_text": copy if media_type == "video" else None,
                "ad_creative_urls": ad_creative_urls,
                "media_type": media_type,
                # Intelligence fields
                "headline": f"{page_name} Active Ad" if page_name and page_name != "Unknown" else None,
                "description": f"Active for {days_running} days" if days_running else None,
            }
        except Exception as e:
            print(f"WARN: Could not extract ad card #{index}. Reason: {e}")
            return None

    def _classify_cookie_consent(self, copy: str) -> str:
        return "Direct Value Proposition"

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

        top_ads = []
        for i, ad in enumerate(ads_data):
            lib_id = ad.get("library_id")
            if lib_id:
                unique_ad_id = str(lib_id)
            else:
                copy_text = ad.get('copy', '') or 'N/A'
                creative_url = ad.get('ad_creative_url', '') or 'N/A'
                c_hash = hashlib.md5(f"{name}_{copy_text}_{creative_url}".encode('utf-8')).hexdigest()[:10]
                slug = re.sub(r'[\W_]+', '', name.lower())
                unique_ad_id = f"{slug}_{i+1}_{c_hash}"

            top_ads.append({
                "rank": i + 1,
                "library_id": lib_id,
                "started_running_on": ad.get('start_date', 'N/A'),
                "days_running": ad.get('days_running'),
                "ad_copy": ad.get('copy', 'N/A').strip() if ad.get('copy') else 'N/A',
                "hook_style": ad.get('hook_style') or 'Direct Value Proposition',
                "cta_text": ad.get('cta_text') or 'Learn More',
                "offer_structure": ad.get('offer_structure') or 'Direct Brand / Product Value (No Explicit Discount)',
                "platforms": ad.get('platforms') or [],
                "landing_page": ad.get('landing_page') or 'N/A',
                "ad_creative_url": ad.get('ad_creative_url') or 'N/A',
                "thumbnail_url": ad.get('thumbnail_url') or ad.get('ad_creative_url') or 'N/A',
                "extracted_frames": ad.get('extracted_frames') or [],
                "transcript_text": ad.get('transcript_text'),
                "ad_creative_urls": ad.get('ad_creative_urls') or [],
                "media_type": ad.get('media_type') or 'image',
                "page_name": ad.get('page_name') or name,
                # Also include normalized fields for API compatibility
                "competitor_name": name,
                "ad_id": unique_ad_id,
                "primary_text": ad.get('copy', 'N/A').strip() if ad.get('copy') else 'N/A',
                "headline": f"{name} Active Ad",
                "description": f"Active for {ad.get('days_running') or 1} days",
                "format": ad.get('media_type') or 'image',
                "run_days": ad.get('days_running') or 1,
                "first_seen": ad.get('start_date', 'N/A'),
                "cta_button_text": ad.get('cta_text') or 'Learn More',
                "permanent_url": ad.get('thumbnail_url') or ad.get('ad_creative_url') or 'N/A',
                "original_url": ad.get('ad_creative_url') or 'N/A',
                "ad_rank": i + 1
            })

        return {
            "competitor_name": name,
            "total_ads_extracted": len(ads_data),
            "summary": f"Successfully extracted top {len(ads_data)} most recent, active ads.",
            "top_ads": top_ads,
            "ads": top_ads
        }
