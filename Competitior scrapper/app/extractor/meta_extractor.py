import logging
import re
import hashlib
from typing import List, Optional
from bs4 import BeautifulSoup
from app.interfaces.i_extractor import IExtractor
from app.schemas.ad import Ad
from datetime import datetime, timezone

logger = logging.getLogger("scraper.meta_extractor")

class MetaExtractor(IExtractor):
    def extract(self, html: str, brand: str) -> List[Ad]:
        # This implementation extracts a single ad since we pass in ad card HTML
        # However, to keep IExtractor interface, we return a list.
        soup = BeautifulSoup(html, "html.parser")
        
        # Extract Library ID
        meta_ad_id = ""
        id_span = soup.find(string=re.compile(r"Library ID:\s*\d+"))
        if id_span:
            match = re.search(r"Library ID:\s*(\d+)", id_span)
            if match:
                meta_ad_id = match.group(1)
        
        if not meta_ad_id:
            # Try finding by span that has "ID: "
            id_span = soup.find("span", string=re.compile(r"ID:\s*\d+"))
            if id_span:
                match = re.search(r"ID:\s*(\d+)", id_span.text)
                if match:
                    meta_ad_id = match.group(1)
            else:
                # Provide a fallback just to let validation drop it later
                meta_ad_id = ""
        
        status = "Inactive"
        if soup.find(string=re.compile(r"Active", re.IGNORECASE)):
            status = "Active"
            
        start_date = None
        date_span = soup.find(string=re.compile(r"Started running on"))
        if date_span:
            start_date = date_span.strip()

        # Text fields
        primary_text_divs = soup.select("div[style*='white-space: pre-wrap;']")
        primary_text = "\n".join([d.get_text(separator=" ").strip() for d in primary_text_divs]) if primary_text_divs else ""

        # Just examples for headline/desc, since Meta obfuscates
        headline_el = soup.find("div", class_=re.compile(r"x1e56ztr"))
        headline = headline_el.get_text(strip=True) if headline_el else ""

        # CTA
        cta_el = soup.find("div", role="button")
        cta = cta_el.get_text(strip=True) if cta_el else ""
        if not cta:
            cta_a = soup.find("a", role="link", string=re.compile(r"^[A-Z][a-z]+ Now|Learn More|Sign Up|Shop Now"))
            cta = cta_a.get_text(strip=True) if cta_a else ""

        # URLs
        image_urls = [img.get("src") for img in soup.find_all("img") if img.get("src")]
        video_urls = [vid.get("src") for vid in soup.find_all("video") if vid.get("src")]
        
        # Platforms
        platforms = []
        for icon in soup.select("div[aria-label]"):
            label = icon.get("aria-label", "")
            if any(p in label for p in ["Facebook", "Instagram", "Messenger", "Audience Network"]):
                platforms.append(label)

        ad = Ad(
            meta_ad_id=meta_ad_id,
            brand=brand,
            status=status,
            headline=headline,
            primary_text=primary_text,
            description="",
            cta=cta,
            landing_url="",
            platforms=list(set(platforms)),
            start_date=start_date,
            image_urls=image_urls,
            video_urls=video_urls,
            scraped_at=datetime.now(timezone.utc),
            worker_id="",
            job_id=""
        )
        
        return [ad]

    def generate_creative_hash(self, ad: Ad, local_media_paths: List[str]) -> str:
        """Generates a SHA-256 hash based on text and local media files"""
        hasher = hashlib.sha256()
        hasher.update((ad.primary_text or "").encode('utf-8'))
        
        for path in local_media_paths:
            try:
                with open(path, "rb") as f:
                    for chunk in iter(lambda: f.read(4096), b""):
                        hasher.update(chunk)
            except Exception as e:
                logger.warning(f"Failed to hash media file {path}: {e}")
                
        return hasher.hexdigest()
