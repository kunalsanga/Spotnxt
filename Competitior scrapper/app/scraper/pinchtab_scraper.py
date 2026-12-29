import logging
import asyncio
import aiohttp
import urllib.parse
from typing import AsyncGenerator, Tuple, Any, Dict
from app.interfaces.i_scraper import IScraper
from app.config import settings
import json

logger = logging.getLogger("scraper.pinchtab")

class PinchTabLocator:
    """Adapter to match Playwright's locator interface for the Pipeline/AssetManager."""
    def __init__(self, session: aiohttp.ClientSession, base_url: str, instance_id: str, element_id: str):
        self.session = session
        self.base_url = base_url
        self.instance_id = instance_id
        self.element_id = element_id

    async def screenshot(self, path: str) -> None:
        url = f"{self.base_url}/instances/{self.instance_id}/screenshot"
        # We assume the API accepts an element parameter to scope the screenshot
        params = {"element": self.element_id}
        
        try:
            async with self.session.get(url, params=params) as resp:
                if resp.status == 200:
                    data = await resp.read()
                    with open(path, "wb") as f:
                        f.write(data)
                else:
                    logger.warning(f"PinchTab screenshot failed for element {self.element_id}: {resp.status}")
        except Exception as e:
            logger.error(f"Error capturing PinchTab screenshot: {e}")


class PinchTabScraper(IScraper):
    def __init__(self):
        self.host = settings.PINCHTAB_HOST
        self.port = settings.PINCHTAB_PORT
        self.base_url = f"{self.host}:{self.port}"
        self.session = None
        self.instance_id = None
        self.capabilities = {}

    async def initialize(self) -> None:
        self.session = aiohttp.ClientSession()
        
        # 1. Capability Detection
        try:
            async with self.session.get(f"{self.base_url}/capabilities", timeout=5) as resp:
                if resp.status == 200:
                    self.capabilities = await resp.json()
                    logger.info(f"PinchTab capabilities: {self.capabilities}")
                else:
                    logger.warning("PinchTab /capabilities not found, assuming defaults.")
        except Exception as e:
            logger.warning(f"Capability check failed: {e}")
            
        # 2. Browser Pool Leasing / Launching Instance
        try:
            logger.info("Requesting browser instance from PinchTab pool...")
            # For this mock/prototype, we use the standard /instances/launch endpoint
            async with self.session.post(f"{self.base_url}/instances/launch", timeout=10) as resp:
                if resp.status in (200, 201):
                    data = await resp.json()
                    self.instance_id = data.get("id")
                    logger.info(f"Leased PinchTab instance: {self.instance_id}")
                else:
                    # Fallback to default instance if launch is unsupported
                    self.instance_id = "default"
                    logger.info("Using default PinchTab instance.")
        except Exception as e:
            logger.error(f"Failed to launch PinchTab instance: {e}")
            self.instance_id = "default"

    async def open_meta_ads(self) -> None:
        # We will directly navigate in the search_brand method to save roundtrips
        pass

    async def search_brand(self, target: str) -> None:
        if not self.session:
            await self.initialize()
            
        query = urllib.parse.quote_plus(target)
        url = f"https://www.facebook.com/ads/library/?active_status=all&ad_type=all&country=ALL&q={query}&search_type=keyword_unordered&media_type=all"
        
        logger.info(f"PinchTab navigating to: {url}")
        nav_url = f"{self.base_url}/instances/{self.instance_id}/navigate"
        
        try:
            async with self.session.post(nav_url, json={"url": url}, timeout=30) as resp:
                if resp.status not in (200, 201):
                    logger.error(f"Failed to navigate: {resp.status}")
            # Give it some time to load
            await asyncio.sleep(3)
        except Exception as e:
            logger.error(f"Navigation error: {e}")

    async def scroll_ads(self) -> None:
        logger.info("Scrolling PinchTab instance...")
        scroll_url = f"{self.base_url}/instances/{self.instance_id}/action"
        payload = {"action": "scroll", "direction": "down", "amount": 1000}
        
        for _ in range(5):
            try:
                async with self.session.post(scroll_url, json=payload, timeout=10) as resp:
                    pass
                await asyncio.sleep(2)
            except Exception as e:
                logger.error(f"Scroll error: {e}")

    async def stream_ads(self, target: str) -> AsyncGenerator[Tuple[str, Any], None]:
        await self.open_meta_ads()
        await self.search_brand(target)
        await self.scroll_ads()
        
        logger.info("Requesting snapshot (accessibility tree) from PinchTab...")
        snapshot_url = f"{self.base_url}/instances/{self.instance_id}/snapshot"
        
        try:
            async with self.session.get(snapshot_url, timeout=30) as resp:
                if resp.status == 200:
                    axtree = await resp.json()
                    
                    # Mock parsing: since we don't have a real PinchTab server,
                    # we will pretend we parsed the axtree and found 'ad_cards'.
                    # In a real implementation, you would traverse the accessibility
                    # tree JSON to find nodes matching ad characteristics.
                    
                    # Assume axtree has a list of ad nodes:
                    ad_nodes = axtree.get("elements", []) if isinstance(axtree, dict) else []
                    
                    if not ad_nodes:
                        logger.warning("No elements found in PinchTab snapshot.")
                        
                    for node in ad_nodes:
                        element_id = node.get("id", "unknown")
                        # Yield the JSON string representation as 'html' equivalent for Extractor,
                        # and a PinchTabLocator for the screenshot adapter.
                        html_equivalent = json.dumps(node)
                        locator = PinchTabLocator(self.session, self.base_url, self.instance_id, element_id)
                        yield html_equivalent, locator
                else:
                    logger.error(f"Snapshot failed with status {resp.status}")
        except Exception as e:
            logger.error(f"Error fetching PinchTab snapshot: {e}")

    async def screenshot(self, locator: Any, path: str) -> None:
        # Handled directly by the PinchTabLocator adapter
        await locator.screenshot(path)

    async def close(self) -> None:
        if self.session:
            # Optionally terminate the leased instance
            if self.instance_id and self.instance_id != "default":
                try:
                    term_url = f"{self.base_url}/instances/{self.instance_id}/terminate"
                    async with self.session.post(term_url, timeout=5) as resp:
                        pass
                except Exception:
                    pass
            await self.session.close()
