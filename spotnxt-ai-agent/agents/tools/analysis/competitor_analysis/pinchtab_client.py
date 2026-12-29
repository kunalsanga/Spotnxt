# agents/tools/analysis/competitor_analysis/pinchtab_client.py
import requests
import time
import logging
from datetime import datetime
from typing import List, Dict, Any

logger = logging.getLogger(__name__)

class PinchtabClient:
    def __init__(self, endpoint: str = "http://localhost:9868"):
        self.endpoint = endpoint
        self.session = requests.Session()

    def _flatten_tree(self, node: dict, results: list = None) -> list:
        if results is None:
            results = []
        name = node.get("name", "")
        if name and isinstance(name, str):
            results.append(name.strip())
        for child in node.get("children", []):
            self._flatten_tree(child, results)
        return results

    def fetch_competitor_ads(self, search_term: str, target_count: int = 20) -> List[Dict[str, Any]]:
        """
        Uses Pinchtab to scrape actual rendered ads from Meta Ads Library.
        """
        try:
            # 1. Ensure Pinchtab is launched
            try:
                self.session.post(f"{self.endpoint}/launch", timeout=10)
            except Exception as e:
                logger.error(f"Failed to launch Pinchtab: {e}")
                return []

            # 2. Open Tab (Search term could be a Page ID or exact keyword, we default to page search)
            # Typically, Q search works for both in the URL.
            url = f"https://www.facebook.com/ads/library/?active_status=all&ad_type=all&country=ALL&q={search_term}&search_type=page"
            logger.info(f"Pinchtab opening: {url}")
            
            payload = {"url": url}
            tab_res = self.session.post(f"{self.endpoint}/navigate", json=payload, timeout=20)
            if tab_res.status_code != 200:
                logger.error(f"Failed to open tab: {tab_res.text}")
                return []

            # 3. Handle Consent / Cookies (Optional but Meta usually requires scrolling)
            time.sleep(5)  # Let initial page load

            # 4. Infinite Scroll Loop
            # We scroll a few times to get a decent amount of ads. 
            # Meta usually loads 15-20 ads per scroll.
            max_scrolls = 5
            for i in range(max_scrolls):
                logger.info(f"Pinchtab scrolling... ({i+1}/{max_scrolls})")
                self.session.post(f"{self.endpoint}/action", json={"kind": "scroll", "direction": "down"}, timeout=10)
                time.sleep(3)

            # 5. Take Accessibility Snapshot (using filter=all exposes raw string URLs in node names sometimes)
            snap_res = self.session.get(f"{self.endpoint}/snapshot?filter=all", timeout=30)
            if snap_res.status_code != 200:
                logger.error("Failed to capture snapshot.")
                return []
                
            snapshot_json = snap_res.json()
            
            # 6. Parse the Accessibility Tree
            import uuid
            
            nodes_array = snapshot_json.get("nodes", [])
            
            # If nodes array is absent, we fallback to old extraction (just strings)
            # but wrap them in dicts with role "StaticText" to match the new loop format
            if not nodes_array:
                flat_strings = self._flatten_tree(snapshot_json)
                nodes_array = [{"name": s, "role": "StaticText"} for s in flat_strings]
            
            ads = []
            current_ad = None
            
            for node in nodes_array:
                name = str(node.get("name", "")).strip().replace("\u200b", "")
                role = str(node.get("role", "")).strip()
                
                if not name:
                    continue
                    
                # New Ad Block Detected using 'Active' / 'Inactive'
                if name == "Active" or name == "Inactive":
                    if current_ad and (current_ad["ad_creative_bodies"] or current_ad["links"] or current_ad["images"]):
                        ads.append(current_ad)
                        
                    current_ad = {
                        "id": str(uuid.uuid4())[:12],
                        "status": name,
                        "ad_creative_bodies": [],
                        "ad_creative_link_titles": [], # Used by legacy code
                        "platforms": [],
                        "days_active": 0,
                        "ad_creation_time": None,
                        "links": [],   # New rich data
                        "images": [],   # New rich data
                        "videos": []
                    }
                    continue
                
                # Inside the Ad Block
                if current_ad:
                    if name.startswith("Started running on"):
                        date_str = name.replace("Started running on", "").strip()
                        current_ad["ad_creation_time"] = date_str
                        try:
                            dt = datetime.strptime(date_str, "%d %b %Y")
                            current_ad["days_active"] = (datetime.now() - dt).days
                        except Exception:
                            current_ad["days_active"] = 1 # Fallback
                    elif " - " in name and current_ad.get("status") == "Inactive" and not current_ad["ad_creation_time"]:
                        current_ad["ad_creation_time"] = name.split(" - ")[0].strip()
                        current_ad["days_active"] = 10 # Estimate
                    elif name.startswith("Platforms:"):
                        current_ad["platforms"] = name.replace("Platforms:", "").strip().split(", ")
                    elif "scontent" in name or "fbcdn" in name or name.startswith("http"):
                        # The ?filter=all trick exposed a raw URL in the name field
                        if ".mp4" in name:
                            if name not in current_ad["videos"]:
                                current_ad["videos"].append(name)
                        else:
                            if name not in current_ad["images"]:
                                current_ad["images"].append(name)
                    elif role == "link":
                        if name not in current_ad["links"]:
                            current_ad["links"].append(name)
                            current_ad["ad_creative_link_titles"].append(name) # maintain backwards compatibility
                    elif role == "image":
                        if name not in current_ad["images"]:
                            current_ad["images"].append(name)
                    elif role in ["button", "StaticText", "paragraph", "heading"]:
                        ignore_list = [
                            "See ad details", "See summary details", "This ad has multiple versions", 
                            "use this creative and text", "These results include ads", "Filters", 
                            ">50,000 results", "All ads", "All", "Platforms"
                        ]
                        import re
                        clean_text = re.sub(r'\s+', ' ', name).strip()
                        if clean_text not in ignore_list and not clean_text.startswith("These results include ads"):
                            if clean_text not in current_ad["ad_creative_bodies"] and clean_text != current_ad.get("status"):
                                current_ad["ad_creative_bodies"].append(clean_text)

            # Append the last ad
            if current_ad and (current_ad["ad_creative_bodies"] or current_ad["links"] or current_ad["images"]):
                ads.append(current_ad)

            # 7. Deliver ALL scraped data (User specifically requested removing aggressive filters)
            # We sort by days active longest, but we don't drop newly launched ads anymore!
            valid_ads = sorted(ads, key=lambda x: x["days_active"], reverse=True)
            
            logger.info(f"Pinchtab successfully scraped {len(valid_ads)} full, rich ad profiles.")
            
            # Close the tab (cleanup) to save memory
            try:
                self.session.post(f"{self.endpoint}/tabs/close", timeout=5)
            except:
                pass
                
            return valid_ads[:target_count]

        except Exception as e:
            logger.error(f"Pinchtab fatal error during scrape: {e}")
            return []
