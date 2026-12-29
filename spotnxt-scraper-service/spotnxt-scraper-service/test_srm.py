import asyncio
from playwright.async_api import async_playwright

async def test_srm_interactive():
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=['--disable-blink-features=AutomationControlled', '--no-sandbox']
        )
        context = await browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36",
            viewport={'width': 1920, 'height': 1080},
            locale='en-US',
            extra_http_headers={'Accept-Language': 'en-US,en;q=0.9'}
        )
        await context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
        page = await context.new_page()

        print("Navigating to Meta Ad Library...")
        await page.goto("https://www.facebook.com/ads/library/?active_status=active&ad_type=all&country=ALL&is_targeted_country=false&media_type=all", wait_until="domcontentloaded", timeout=60000)
        await page.wait_for_timeout(3000)

        # Cookie consent
        try:
            cookie_btn = page.locator('button[data-cookiebanner="accept_button"]').first
            if await cookie_btn.is_visible():
                await cookie_btn.click()
                print("Cookie accepted")
        except Exception:
            pass

        # Ad category dropdown
        print("Selecting category All ads...")
        try:
            ad_cat = page.locator('div[role="combobox"]').filter(has_text="Ad category").first
            if await ad_cat.is_visible():
                await ad_cat.click()
                await page.wait_for_timeout(1000)
                all_ads = page.locator('text="All ads"').first
                await all_ads.click()
                await page.wait_for_timeout(1000)
        except Exception as e:
            print(f"Category selection note: {e}")

        # Search input
        search_input = page.locator('input[placeholder="Search by keyword or advertiser"]').first
        await search_input.fill("SRM Institute of Science and Technology")
        await page.wait_for_timeout(2000)

        # Press Enter to perform Keyword search
        print("Pressing Enter for keyword search...")
        await search_input.press("Enter")
        await page.wait_for_timeout(6000)

        # Count ad cards
        buttons = page.locator('text="See ad details"')
        count = await buttons.count()
        print(f"Found {count} ad cards with 'See ad details'")

        lib_ids = page.locator('span:has-text("Library ID:")')
        lib_count = await lib_ids.count()
        print(f"Found {lib_count} Library IDs")

        await page.screenshot(path="srm_interactive_result.png")
        print("Screenshot saved to srm_interactive_result.png")
        await browser.close()

if __name__ == "__main__":
    asyncio.run(test_srm_interactive())
