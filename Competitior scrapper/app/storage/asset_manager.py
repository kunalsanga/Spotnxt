import os
import json
import logging
import asyncio
import aiohttp
from typing import Optional, List, Any
from datetime import datetime

logger = logging.getLogger("scraper.storage.assets")

class AssetManager:
    def __init__(self, brand: str, base_dir: str = "outputs"):
        self.brand = brand
        self.base_dir = base_dir
        
        # run_YYYYMMDD_HHMMSS
        self.run_folder = f"run_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        self.brand_run_dir = os.path.join(self.base_dir, self.brand, self.run_folder)
        os.makedirs(self.brand_run_dir, exist_ok=True)
        
    def _get_ad_dir(self, ad_id: str) -> str:
        # Sanitize ad_id
        safe_ad_id = "".join(c for c in ad_id if c.isalnum() or c in ('_', '-')).strip()
        if not safe_ad_id:
            safe_ad_id = "unknown_ad"
            
        ad_dir = os.path.join(self.brand_run_dir, safe_ad_id)
        os.makedirs(ad_dir, exist_ok=True)
        return ad_dir

    async def save_screenshot(self, locator: Any, ad_id: str) -> Optional[str]:
        ad_dir = self._get_ad_dir(ad_id)
        path = os.path.join(ad_dir, "screenshot.png")
        for attempt in range(3):
            try:
                await locator.screenshot(path=path)
                return path
            except Exception as e:
                logger.warning(f"Screenshot attempt {attempt+1} failed for {ad_id}: {e}")
                await asyncio.sleep(1)
        return None

    def save_html(self, html: str, ad_id: str) -> str:
        ad_dir = self._get_ad_dir(ad_id)
        path = os.path.join(ad_dir, "page.html")
        with open(path, "w", encoding="utf-8") as f:
            f.write(html)
        return path

    def save_json(self, data: dict, ad_id: str) -> str:
        ad_dir = self._get_ad_dir(ad_id)
        path = os.path.join(ad_dir, "metadata.json")
        # Handle datetime serialization
        clean_data = {}
        for k, v in data.items():
            if isinstance(v, datetime):
                clean_data[k] = v.isoformat()
            else:
                clean_data[k] = v
                
        with open(path, "w", encoding="utf-8") as f:
            json.dump(clean_data, f, indent=2)
        return path

    def save_raw_manifest(self, ad: Any, html: str) -> str:
        ad_dir = self._get_ad_dir(ad.meta_ad_id)
        path = os.path.join(ad_dir, "manifest.json")
        manifest = {
            "ad_id": ad.meta_ad_id,
            "brand": ad.brand,
            "screenshot": ad.screenshot_path,
            "html": html,
            "images": ad.image_urls,
            "videos": ad.video_urls,
            "worker": ad.worker_id,
            "scraped_at": ad.scraped_at.isoformat() if hasattr(ad.scraped_at, 'isoformat') else ad.scraped_at,
            "version": "1.0"
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2)
        return path

    async def download_media(self, urls: List[str], ad_id: str, media_type: str) -> List[str]:
        ad_dir = self._get_ad_dir(ad_id)
        saved_paths = []
        
        async with aiohttp.ClientSession() as session:
            for i, url in enumerate(urls):
                if not url or not url.startswith("http"):
                    continue
                    
                ext = ".mp4" if media_type == "video" else ".jpg"
                filename = f"{media_type}_{i+1}{ext}"
                path = os.path.join(ad_dir, filename)
                
                success = False
                for attempt in range(3):
                    try:
                        async with session.get(url, timeout=15) as response:
                            if response.status == 200:
                                with open(path, "wb") as f:
                                    f.write(await response.read())
                                saved_paths.append(path)
                                success = True
                                break
                            else:
                                logger.warning(f"Failed to download {url}, status: {response.status}")
                    except Exception as e:
                        logger.warning(f"Download attempt {attempt+1} failed for {url}: {e}")
                        await asyncio.sleep(1)
                        
                if not success:
                    logger.error(f"Completely failed to download media {url} for ad {ad_id}")
                    
        return saved_paths
