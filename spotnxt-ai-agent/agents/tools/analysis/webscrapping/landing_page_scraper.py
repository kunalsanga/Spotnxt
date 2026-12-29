import logging
import httpx
from bs4 import BeautifulSoup
from typing import Dict, Any, Optional

logger = logging.getLogger(__name__)

class LandingPageScraper:
    """
    A simple scraper to fetch text content from a landing page URL.
    Used for consistency checks between ad creative and landing page.
    """

    def __init__(self, timeout: int = 10):
        self.timeout = timeout
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36",
            "Accept-Language": "en-US,en;q=0.9"
        }

    async def scrape_url(self, url: str) -> Dict[str, Any]:
        """
        Fetches the URL and extracts text content.
        
        Returns:
            Dict containing:
            - status: "start" | "success" | "error"
            - content: extracted text (if success)
            - error: error message (if error)
            - url: the original url
        """
        logger.info(f"🕸️ [SCRAPER] Fetching URL: {url}")
        
        if not url:
            return {"status": "error", "error": "No URL provided", "url": url}

        try:
            async with httpx.AsyncClient(timeout=self.timeout, follow_redirects=True, headers=self.headers) as client:
                response = await client.get(url)
                
                if response.status_code >= 400:
                    logger.warning(f"⚠️ [SCRAPER] Failed to fetch {url}. Status: {response.status_code}")
                    return {
                        "status": "error", 
                        "error": f"HTTP {response.status_code}", 
                        "url": url
                    }

                # Parse HTML
                soup = BeautifulSoup(response.text, "html.parser")
                
                # Remove scripts and styles
                for script in soup(["script", "style", "nav", "footer", "header"]):
                    script.extract()
                
                # Get text
                text = soup.get_text(separator=" ", strip=True)
                
                # Basic cleaning (truncate if too long for LLM context)
                cleaned_text = " ".join(text.split())[:15000] # Limit to ~15k chars
                
                logger.info(f"✅ [SCRAPER] successfully fetched {len(cleaned_text)} chars from {url}")
                
                return {
                    "status": "success",
                    "content": cleaned_text,
                    "title": soup.title.string if soup.title else "",
                    "url": url
                }

        except httpx.TimeoutException:
            logger.error(f"❌ [SCRAPER] Timeout fetching {url}")
            return {"status": "error", "error": "Timeout", "url": url}
            
        except httpx.RequestError as e:
            logger.error(f"❌ [SCRAPER] Request error for {url}: {e}")
            return {"status": "error", "error": f"Request Error: {str(e)}", "url": url}
            
        except Exception as e:
            logger.error(f"❌ [SCRAPER] Unexpected error for {url}: {e}")
            return {"status": "error", "error": f"Unexpected Error: {str(e)}", "url": url}
