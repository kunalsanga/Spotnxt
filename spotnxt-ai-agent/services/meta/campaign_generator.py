# services/meta/campaign_generator.py
"""
AI Campaign Generator Service — Universal Creative Strategy Engine v4

Architecture:
  Document / URL / Goal
       ↓
  Business intelligence extraction
       ↓
  Psychological analysis (pains, desires, objections, triggers)
       ↓
  Audience clustering (industry-aware)
       ↓
  Hook generation (funnel-aware psychology)
       ↓
  Copy rewriting (objection-handling, social proof)
       ↓
  Creative strategy (industry-aware visuals, ad type selection)
       ↓
  Ad generation (objective-aware CTA, emotion-aware copy)

Fixes applied (v4):
  1. CRITICAL: `intelligence` is now passed into _generate_campaign_with_predefined_adsets()
  2. INTEREST_LIBRARY is now actively used for industry-aware targeting
  3. Ad types are now dynamic (IMAGE / VIDEO / CAROUSEL) per product type
  4. CTA engine is now objective × product-type aware (not just funnel stage)
  5. Visual strategy engine (VISUAL_STYLES) applied per industry
  6. Funnel psychology engine: pain → emotion → persuasion → CTA
  7. Objection-handling engine: objections drive ad copy variants
"""

import json
import logging
import re
import textwrap
from typing import Any, Dict, List, Optional

from utils.currency import get_currency_symbol, get_currency_multiplier

import httpx
from bs4 import BeautifulSoup
import os

from services.llm import LLMService, get_llm
from services.llm_api import call_llm
from services.screenshot_service import capture_landing_page_screenshot, capture_product_image_from_page

log = logging.getLogger("campaign_generator")


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

AFFILIATE_URL_PATTERNS = (
    "amazon.", "amzn.", "flipkart.", "myntra.", "snapdeal.",
    "affiliate", "clickbank.", "shareasale.", "cj.com",
)

_GOAL_TO_OBJECTIVE_MAP = {
    "traffic":    "OUTCOME_TRAFFIC",   "visit":    "OUTCOME_TRAFFIC",
    "lead":       "OUTCOME_LEADS",     "contact":  "OUTCOME_LEADS",
    "sale":       "OUTCOME_SALES",     "purchase": "OUTCOME_SALES",
    "awareness":  "OUTCOME_AWARENESS", "brand":    "OUTCOME_AWARENESS",
    "engagement": "OUTCOME_ENGAGEMENT",
    "app":        "OUTCOME_APP_PROMOTION", "download": "OUTCOME_APP_PROMOTION",
}

# Known valid Meta CTAs
_ALL_CTAS = {
    "LEARN_MORE", "SHOP_NOW", "SIGN_UP", "GET_QUOTE", "CONTACT_US",
    "SEND_MESSAGE", "WATCH_MORE", "ORDER_NOW", "GET_OFFER",
    "SUBSCRIBE", "BOOK_NOW", "DOWNLOAD", "INSTALL_APP", "APPLY_NOW",
    "BOOK_TRAVEL", "GET_DIRECTIONS", "WATCH_VIDEO", "OPEN_LINK",
    "SEND_WHATSAPP_MESSAGE", "CALL_NOW"
}

# Mapping natural language or common synonyms to valid Meta CTAs
_CTA_SYNONYMS = {
    "SIGNIN": "SIGN_UP",
    "SIGN_IN": "SIGN_UP",
    "REGISTER": "SIGN_UP",
    "CONTACT_NOW": "CONTACT_US",
    "CONTACT": "CONTACT_US",
    "TALK_TO_US": "SEND_MESSAGE",
    "CHAT_NOW": "SEND_MESSAGE",
    "MESSAGE_US": "SEND_MESSAGE",
    "BUY_NOW": "SHOP_NOW",
    "PURCHASE": "SHOP_NOW",
    "BOOK_TOUR": "BOOK_NOW",
    "ENQUIRE": "GET_QUOTE",
    "ENROLL": "APPLY_NOW",
    "ADMISSION": "APPLY_NOW",
    "WHATSAPP": "SEND_WHATSAPP_MESSAGE",
    "CALL": "CALL_NOW",
}

# ---------------------------------------------------------------------------
# FIX #2 — INTEREST LIBRARY (now actively used for industry-aware targeting)
# ---------------------------------------------------------------------------

INTEREST_LIBRARY: Dict[str, List[str]] = {
    "education": [
        "Higher education", "Engineering", "Career development",
        "College admissions", "Scholarships", "Online learning",
    ],
    "fitness": [
        "Fitness and wellness", "Gym", "Weight loss",
        "Bodybuilding", "Yoga", "Health and wellness",
    ],
    "fashion": [
        "Fashion accessories", "Online shopping", "Streetwear",
        "Luxury goods", "Clothing", "Beauty",
    ],
    "saas": [
        "Software as a service", "Business productivity",
        "Digital transformation", "Startups", "Entrepreneurship",
        "Marketing technology",
    ],
    "restaurant": [
        "Food delivery", "Restaurants", "Fast food",
        "Dining out", "Foodies", "Local restaurants",
    ],
    "ecommerce": [
        "Online shopping", "E-commerce", "Consumer electronics",
        "Product reviews", "Deals and coupons", "Amazon",
    ],
    "real_estate": [
        "Real estate", "Property investment", "Home ownership",
        "Interior design", "Mortgage", "First-time home buyers",
    ],
    "automotive": [
        "Cars", "Automobiles", "Electric vehicles",
        "Car buying", "Auto repair", "Luxury vehicles",
    ],
    "healthcare": [
        "Health", "Medical care", "Wellness",
        "Mental health", "Telemedicine", "Healthcare technology",
    ],
    "beauty": [
        "Skincare", "Beauty products", "Cosmetics",
        "Makeup", "Anti-aging", "Natural beauty",
    ],
    "finance": [
        "Personal finance", "Investing", "Stock market",
        "Cryptocurrency", "Financial planning", "Insurance",
    ],
    "b2b": [
        "Business", "Entrepreneurship", "LinkedIn",
        "Enterprise software", "Business growth", "Leadership",
    ],
    "local": [
        "Local business", "Community events", "Neighbourhood",
        "Small business", "Local services", "City guide",
    ],
    "luxury": [
        "Luxury goods", "High-end fashion", "Fine dining",
        "Premium brands", "Exclusive experiences", "Ultra-high-net-worth",
    ],
    "travel": [
        "Travel", "Tourism", "Vacation planning",
        "Hotels", "Airlines", "Adventure travel",
    ],
    "food": [
        "Cooking", "Recipes", "Food and drink",
        "Healthy eating", "Meal delivery", "Organic food",
    ],
}

# ---------------------------------------------------------------------------
# FIX #3 — AD TYPE ENGINE (dynamic per product type)
# ---------------------------------------------------------------------------

AD_TYPES_BY_PRODUCT: Dict[str, List[str]] = {
    "ecommerce":   ["IMAGE", "CAROUSEL", "VIDEO"],
    "saas":        ["VIDEO", "IMAGE"],
    "service":     ["IMAGE", "VIDEO"],
    "local":       ["IMAGE", "VIDEO"],
    "b2b":         ["VIDEO", "IMAGE"],
    "info_product": ["VIDEO", "IMAGE"],
    "restaurant":  ["IMAGE", "VIDEO", "CAROUSEL"],
    "real_estate": ["IMAGE", "CAROUSEL", "VIDEO"],
    "luxury":      ["IMAGE", "VIDEO"],
    "healthcare":  ["IMAGE", "VIDEO"],
    "beauty":      ["IMAGE", "CAROUSEL", "VIDEO"],
    "automotive":  ["VIDEO", "IMAGE", "CAROUSEL"],
    "finance":     ["IMAGE", "VIDEO"],
}

# ---------------------------------------------------------------------------
# FIX #4 — CTA ENGINE (objective × product-type aware)
# ---------------------------------------------------------------------------

CTA_BY_OBJECTIVE: Dict[str, Dict[str, str]] = {
    "OUTCOME_SALES": {
        "ecommerce":   "SHOP_NOW",
        "service":     "CONTACT_US",
        "saas":        "SIGN_UP",
        "local":       "BOOK_NOW",
        "restaurant":  "ORDER_NOW",
        "real_estate": "GET_QUOTE",
        "luxury":      "SHOP_NOW",
        "automotive":  "GET_QUOTE",
        "beauty":      "SHOP_NOW",
        "finance":     "GET_QUOTE",
        "b2b":         "CONTACT_US",
        "default":     "SHOP_NOW",
    },
    "OUTCOME_LEADS": {
        "service":     "GET_QUOTE",
        "education":   "APPLY_NOW",
        "b2b":         "CONTACT_US",
        "real_estate": "GET_QUOTE",
        "healthcare":  "CONTACT_US",
        "finance":     "GET_QUOTE",
        "saas":        "SIGN_UP",
        "local":       "BOOK_NOW",
        "default":     "GET_QUOTE",
    },
    "OUTCOME_ENGAGEMENT": {
        "default": "LEARN_MORE",
    },
    "OUTCOME_AWARENESS": {
        "default": "LEARN_MORE",
    },
    "OUTCOME_TRAFFIC": {
        "default": "LEARN_MORE",
    },
}

# ---------------------------------------------------------------------------
# FIX #5 — VISUAL STRATEGY ENGINE (industry-aware image prompts)
# ---------------------------------------------------------------------------

VISUAL_STYLES: Dict[str, Dict[str, str]] = {
    "luxury": {
        "contrast":   "dark cinematic lighting with premium gold highlights and deep shadows",
        "style":      "luxury commercial photography — editorial magazine aesthetic",
        "archetype":  "luxury_dtc",
    },
    "fitness": {
        "contrast":   "high-energy neon gym lighting with sharp shadows and dynamic angles",
        "style":      "transformation-focused fitness photography — before/after energy",
        "archetype":  "emotional_transformation",
    },
    "saas": {
        "contrast":   "clean modern UI-focused composition with soft gradients and product screenshots",
        "style":      "tech startup advertising aesthetic — sleek, minimal, product-led",
        "archetype":  "premium_saas",
    },
    "restaurant": {
        "contrast":   "warm moody food photography lighting with rich textures and bokeh",
        "style":      "high-end food commercial aesthetic — Michelin-level plating photography",
        "archetype":  "product_showcase",
    },
    "ecommerce": {
        "contrast":   "bright studio lighting with clean white or lifestyle backgrounds",
        "style":      "DTC product photography — lifestyle or flat-lay commercial",
        "archetype":  "luxury_dtc",
    },
    "real_estate": {
        "contrast":   "golden hour architectural photography with wide-angle drama",
        "style":      "premium real estate advertising — aspirational lifestyle staging",
        "archetype":  "emotional_transformation",
    },
    "healthcare": {
        "contrast":   "clean clinical whites with warm human-centred photography",
        "style":      "trustworthy healthcare advertising — calm, professional, compassionate",
        "archetype":  "founder_story",
    },
    "beauty": {
        "contrast":   "soft feminine lighting with pastel backgrounds and macro product shots",
        "style":      "high-end beauty editorial — clean skin, glass skin, radiance photography",
        "archetype":  "before_after",
    },
    "finance": {
        "contrast":   "professional dark-mode design with gold/green accents and data visualization",
        "style":      "premium financial services advertising — trust, authority, ROI focused",
        "archetype":  "comparison_ad",
    },
    "b2b": {
        "contrast":   "corporate modern lighting with clean office environments and data charts",
        "style":      "B2B enterprise advertising — professional authority, ROI driven",
        "archetype":  "premium_saas",
    },
    "education": {
        "contrast":   "bright optimistic campus photography with vibrant student energy",
        "style":      "aspirational education advertising — success, transformation, future",
        "archetype":  "emotional_transformation",
    },
    "automotive": {
        "contrast":   "dramatic motion blur photography with cinematic low-angle shots",
        "style":      "automotive advertising — speed, precision, engineering beauty",
        "archetype":  "luxury_dtc",
    },
    "local": {
        "contrast":   "warm community-focused photography with authentic local atmosphere",
        "style":      "local business advertising — authentic, relatable, neighbourhood feel",
        "archetype":  "ugc_style",
    },
    "travel": {
        "contrast":   "golden hour travel photography with sweeping landscapes and human scale",
        "style":      "aspirational travel advertising — wanderlust, discovery, freedom",
        "archetype":  "emotional_transformation",
    },
}

_DEFAULT_VISUAL_STYLE = {
    "contrast":   "high contrast social ad lighting with clear focal point",
    "style":      "modern premium advertising — clean, conversion-optimised",
    "archetype":  "comparison_ad",
}

# ---------------------------------------------------------------------------
# FIX #6 — FUNNEL PSYCHOLOGY ENGINE (pain → emotion → persuasion → CTA)
# ---------------------------------------------------------------------------

FUNNEL_PSYCHOLOGY: Dict[str, Dict[str, str]] = {
    "COLD": {
        "entry_emotion":  "curiosity or pattern interrupt",
        "core_mechanism": "expose hidden problem or create awareness of a gap",
        "persuasion":     "storytelling, relatability, social proof of the problem existing",
        "copy_tone":      "conversational, empathetic, question-led",
        "hook_formula":   "Did you know [surprising fact about their problem]? / Here's why most [audience] struggle with [pain]...",
    },
    "WARM": {
        "entry_emotion":  "desire and FOMO",
        "core_mechanism": "show the solution and its specific benefits clearly",
        "persuasion":     "social proof, testimonials, comparison to status quo",
        "copy_tone":      "benefit-driven, credibility-heavy, urgency-building",
        "hook_formula":   "[Number] people have already [achieved result] using [solution]. Here's how...",
    },
    "HOT": {
        "entry_emotion":  "urgency and loss aversion",
        "core_mechanism": "eliminate final objections, create scarcity, make action feel safe",
        "persuasion":     "guarantee, scarcity, risk reversal, final nudge",
        "copy_tone":      "direct, urgent, action-oriented, objection-crushing",
        "hook_formula":   "Last chance — [offer/result] expires [when]. Don't miss [specific outcome].",
    },
}

# ---------------------------------------------------------------------------
# Product Image Extraction Helper
# ---------------------------------------------------------------------------

def _extract_product_image(soup: BeautifulSoup, url: str) -> str:
    """
    Extract the main product image URL from a parsed HTML page.
    Uses a priority-ordered strategy:
      1. og:image meta tag (universal, most reliable — CDN-hosted, always accessible)
      2. Amazon-specific selectors (#landingImage, #imgBlkFront, .a-dynamic-image)
      3. Flipkart-specific selectors (._396cs4 img, .CXW8mj img)
      4. Generic: first <img> with product-like attributes
    Returns empty string if no image found.
    """
    import urllib.parse
    import json as _json

    def _abs(img_url: str) -> str:
        """Convert relative URL to absolute, fixing any double-protocol prefix."""
        if not img_url:
            return ""
        # Normalise double-protocol prefixes that can appear from parsing errors
        # e.g. "httpss://" → "https://",  "httphttps://" → "https://"
        img_url = re.sub(r'^https?s://', 'https://', img_url)
        img_url = re.sub(r'^https?https?://', 'https://', img_url)
        if img_url.startswith("//"):
            return "https:" + img_url
        if img_url.startswith("/"):
            parsed = urllib.parse.urlparse(url)
            return f"{parsed.scheme}://{parsed.netloc}{img_url}"
        if not img_url.startswith("http"):
            return ""
        return img_url

    def _is_valid_product_image(img_url: str) -> bool:
        """Filter out tiny icons, tracking pixels, and non-product images."""
        if not img_url:
            return False
        skip_patterns = (
            "pixel", "tracking", "spacer", "blank",
            "sprite", "badge", "1x1", "transparent", "placeholder",
            "data:image",                                   # inline base64 placeholders
            "fls-eu.", "fls-na.", "fls-fe.",               # Amazon tracking/analytics
            "oc-csi", "requestId",                          # Amazon CSI tracking
            "/gp/r.html",                                   # Amazon redirect tracking
            "images-na.ssl-images-amazon.com/images/G/",   # Amazon UI assets
        )
        lower = img_url.lower()
        if any(p in lower for p in skip_patterns):
            return False
        # Valid product images must have an image extension OR a CDN image path
        has_image_ext = any(lower.endswith(ext) or f"{ext}?" in lower or f"{ext}#" in lower
                          for ext in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif"))
        has_image_path = any(seg in lower for seg in ("/images/", "/image/", "/photos/", "/media/", "/img/"))
        return has_image_ext or has_image_path

    # ── Strategy 1: og:image meta tag (most reliable, CDN-hosted) ─────────
    og_tag = (
        soup.find("meta", attrs={"property": "og:image"})
        or soup.find("meta", attrs={"name": "og:image"})
    )
    if og_tag:
        og_url = og_tag.get("content", "").strip()
        log.info(f"[SCRAPER] 🔎 Strategy 1 (og:image): Found raw value → {og_url[:120] if og_url else 'EMPTY'}")
        if og_url and _is_valid_product_image(og_url):
            final = _abs(og_url)
            log.info(f"[SCRAPER] ✅ Strategy 1 (og:image): ACCEPTED → {final}")
            return final
        else:
            log.warning(f"[SCRAPER] ❌ Strategy 1 (og:image): REJECTED (tracking pixel or invalid) → {og_url[:120] if og_url else 'EMPTY'}")
    else:
        log.info("[SCRAPER] 🔎 Strategy 1 (og:image): No og:image tag found on page")

    # ── Strategy 2: Amazon-specific selectors ─────────────────────────────
    is_amazon = any(d in url.lower() for d in ("amazon.", "amzn."))
    if is_amazon:
        log.info("[SCRAPER] 🔎 Strategy 2 (Amazon selectors): Detected Amazon URL, trying product image selectors")

        # Try standard Amazon image element selectors
        for selector in ["#landingImage", "#imgBlkFront", "#main-image"]:
            tag = soup.select_one(selector)
            if tag:
                # Amazon uses data-old-hires for high-res, or src
                img = tag.get("data-old-hires") or tag.get("src", "")
                log.info(f"[SCRAPER]   → Selector '{selector}': data-old-hires={tag.get('data-old-hires', 'N/A')[:80]}, src={tag.get('src', 'N/A')[:80]}")
                if img and _is_valid_product_image(img):
                    final = _abs(img)
                    log.info(f"[SCRAPER] ✅ Strategy 2 (Amazon '{selector}'): ACCEPTED → {final}")
                    return final
                else:
                    log.warning(f"[SCRAPER]   → Selector '{selector}' found but image REJECTED")
            else:
                log.info(f"[SCRAPER]   → Selector '{selector}': not found on page")

        # Amazon's data-a-dynamic-image contains a JSON dict: {"url": [w, h], ...}
        # The last/largest key is usually the highest resolution product image
        dyn_tag = soup.select_one("[data-a-dynamic-image]")
        if dyn_tag:
            dyn_raw = dyn_tag.get("data-a-dynamic-image", "{}")
            log.info(f"[SCRAPER]   → data-a-dynamic-image found: {dyn_raw[:200]}")
            try:
                dyn_map = _json.loads(dyn_raw)
                # Sort by image area (width * height) descending → pick largest
                best_url = max(dyn_map.keys(), key=lambda u: (dyn_map[u][0] * dyn_map[u][1]))
                if best_url and _is_valid_product_image(best_url):
                    final = _abs(best_url)
                    log.info(f"[SCRAPER] ✅ Strategy 2 (data-a-dynamic-image largest): ACCEPTED → {final}")
                    return final
                else:
                    log.warning(f"[SCRAPER]   → data-a-dynamic-image best URL REJECTED: {best_url[:100]}")
            except Exception as je:
                log.warning(f"[SCRAPER]   → Failed to parse data-a-dynamic-image JSON: {je}")

        # .a-dynamic-image: fallback src/data-old-hires
        dyn_img_tag = soup.select_one(".a-dynamic-image")
        if dyn_img_tag:
            img = dyn_img_tag.get("data-old-hires") or dyn_img_tag.get("src", "")
            log.info(f"[SCRAPER]   → .a-dynamic-image: {img[:100] if img else 'EMPTY'}")
            if img and _is_valid_product_image(img):
                final = _abs(img)
                log.info(f"[SCRAPER] ✅ Strategy 2 (.a-dynamic-image): ACCEPTED → {final}")
                return final
        # ── Strategy 2b: Raw HTML regex scan for Amazon CDN image URLs ──────
        # Amazon serves JS-rendered pages to scrapers, so DOM selectors fail.
        # But image URLs are always embedded in the raw HTML (script tags, JSON).
        # Regex finds ALL m.media-amazon.com CDN image URLs in the page source.
        log.info("[SCRAPER] 🔎 Strategy 2b (Amazon raw HTML regex): Scanning page source for CDN image URLs...")
        amazon_cdn_pattern = re.compile(
            r'https://m\.media-amazon\.com/images/I/[A-Za-z0-9+%\-._]+\.(?:jpg|jpeg|png|webp)',
            re.IGNORECASE
        )
        # Also handle URL-encoded versions inside JSON strings
        raw_html = str(soup)
        all_cdn_urls = list(dict.fromkeys(amazon_cdn_pattern.findall(raw_html)))  # deduplicate, preserve order

        # Filter: skip Amazon UI assets (spinners, icons, etc.) — product images have longer IDs
        def _size_score(u: str) -> int:
            """Extract size hint from URL like _SL1500_ → 1500, otherwise 0."""
            m = re.search(r'_SL(\d+)_', u)
            return int(m.group(1)) if m else 0

        ui_skip = re.compile(r'/(UI|sprite|grey-pixel|transparent-pixel|nav|loading|spinner)', re.I)
        product_urls = [u for u in all_cdn_urls if not ui_skip.search(u)]
        log.info(f"[SCRAPER]   → Found {len(all_cdn_urls)} total CDN URLs, {len(product_urls)} after filtering UI assets")

        if product_urls:
            # Prefer larger images — sort by size score descending
            product_urls.sort(key=_size_score, reverse=True)
            log.info(f"[SCRAPER]   → Top candidates: {[u[:80] for u in product_urls[:3]]}")
            for candidate in product_urls[:5]:
                if _is_valid_product_image(candidate):
                    final = _abs(candidate)
                    log.info(f"[SCRAPER] ✅ Strategy 2b (raw HTML regex, score={_size_score(candidate)}): ACCEPTED → {final}")
                    return final
            log.warning("[SCRAPER] ❌ Strategy 2b: All CDN candidates rejected by validator")
        else:
            log.warning("[SCRAPER] ❌ Strategy 2b: No Amazon CDN image URLs found in raw HTML")

    else:
        log.info("[SCRAPER] 🔎 Strategy 2 (Amazon): Skipped — not an Amazon URL")

    # ── Strategy 3: Flipkart-specific selectors ───────────────────────────
    is_flipkart = "flipkart." in url.lower()
    if is_flipkart:
        log.info("[SCRAPER] 🔎 Strategy 3 (Flipkart selectors): Detected Flipkart URL")
        for selector in ["._396cs4 img", ".CXW8mj img", "._2r_T1I img"]:
            tag = soup.select_one(selector)
            if tag:
                img = tag.get("src", "")
                log.info(f"[SCRAPER]   → Flipkart selector '{selector}': {img[:100] if img else 'EMPTY'}")
                if img and _is_valid_product_image(img):
                    final = _abs(img)
                    log.info(f"[SCRAPER] ✅ Strategy 3 (Flipkart '{selector}'): ACCEPTED → {final}")
                    return final
    else:
        log.info("[SCRAPER] 🔎 Strategy 3 (Flipkart): Skipped — not a Flipkart URL")

    # ── Strategy 4: Generic — first large img in product-like container ───
    log.info("[SCRAPER] 🔎 Strategy 4 (Generic product containers): Scanning page...")
    product_containers = soup.find_all(
        class_=re.compile(r"product|gallery|hero|main.?image|primary.?image", re.I)
    )
    log.info(f"[SCRAPER]   → Found {len(product_containers)} product-like containers")
    for container in product_containers:
        img_tag = container.find("img")
        if img_tag:
            img = img_tag.get("src", "")
            if img and _is_valid_product_image(img):
                final = _abs(img)
                log.info(f"[SCRAPER] ✅ Strategy 4 (product container): ACCEPTED → {final}")
                return final

    # Last resort: first <img> with reasonable dimensions
    log.info("[SCRAPER] 🔎 Strategy 4 (Last resort — any large img): Scanning first 10 images...")
    for img_tag in soup.find_all("img", limit=10):
        img = img_tag.get("src", "")
        width = img_tag.get("width", "")
        height = img_tag.get("height", "")
        try:
            if width and int(width) < 100:
                continue
            if height and int(height) < 100:
                continue
        except (ValueError, TypeError):
            pass
        if img and _is_valid_product_image(img):
            final = _abs(img)
            log.info(f"[SCRAPER] ✅ Strategy 4 (last resort img): ACCEPTED → {final}")
            return final

    log.warning("[SCRAPER] ❌ All strategies exhausted — no valid product image found on page")
    return ""


# ---------------------------------------------------------------------------
# Product Scraper
# ---------------------------------------------------------------------------

async def scrape_product_url(url: str) -> Dict[str, str]:
    """
    3-stage product scraper:
    1) Fast httpx scrape with real browser headers.
    2) URL path slug extraction (Amazon /Product-Name/dp/ASIN).
    3) DuckDuckGo ASIN lookup — bypasses Amazon CAPTCHA entirely.

    Now also extracts product image URL from:
    - og:image meta tag (universal, most reliable)
    - Amazon-specific selectors (#landingImage, #imgBlkFront, .a-dynamic-image)
    - Flipkart-specific selectors (._396cs4 img, .CXW8mj img)
    - Generic large <img> fallback
    """
    import urllib.parse

    _GENERIC_AMAZON_TITLES = {"Amazon.in", "Amazon.com", "Amazon", ""}

    # ── Stage 1: Fast httpx scrape ───────────────────────────────────────────
    final_url = url
    title = ""
    description = ""
    price = "N/A"
    image_url = ""
    try:
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Accept-Encoding": "gzip, deflate, br",
            "Connection": "keep-alive",
            "Upgrade-Insecure-Requests": "1",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "none",
            "Sec-Fetch-User": "?1",
            "Cache-Control": "max-age=0",
        }
        async with httpx.AsyncClient(follow_redirects=True, timeout=20, headers=headers) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            final_url = str(resp.url)

        soup = BeautifulSoup(resp.text, "html.parser")

        def _meta(name: str, prop: str = "") -> str:
            tag = (
                soup.find("meta", attrs={"name": name})
                or soup.find("meta", attrs={"property": prop or name})
            )
            return tag.get("content", "").strip() if tag else ""

        title = (
            _meta("og:title", "og:title")
            or (soup.title.string.strip() if soup.title else "")
            or ""
        )
        description = (
            _meta("og:description", "og:description")
            or _meta("description")
            or " ".join(p.get_text(" ", strip=True) for p in soup.find_all("p")[:3])[:500]
            or ""
        )
        price_tag = soup.find(class_=re.compile(r"price", re.I))
        price = price_tag.get_text(strip=True) if price_tag else "N/A"

        # ── Extract product image URL ─────────────────────────────────────
        image_url = _extract_product_image(soup, url)
        if image_url:
            log.info(f"[SCRAPER] 🖼️ Product image found: {image_url[:100]}")

        # Clean up Amazon-branded generic titles
        if title in _GENERIC_AMAZON_TITLES:
            title = ""

        if title:
            log.info(f"[SCRAPER] Stage 1 success: '{title}'")
            return {"title": title, "description": description or "N/A", "price": price, "image_url": image_url}

    except Exception as exc:
        log.warning(f"[SCRAPER] Stage 1 (httpx) failed for {url}: {exc}")

    # ── Stage 2: Extract product name from URL path slug ─────────────────────
    try:
        parsed = urllib.parse.urlparse(final_url)
        path_parts = [p for p in parsed.path.split("/") if p]
        if len(path_parts) >= 2 and path_parts[-2].upper() == "DP":
            slug = path_parts[-3] if len(path_parts) >= 3 else path_parts[0]
        elif len(path_parts) >= 2 and path_parts[1].upper() == "DP":
            slug = path_parts[0]
        else:
            slug = ""

        if slug and slug.upper() not in {"DP", "B000LQUA6M"} and len(slug) > 5:
            title = slug.replace("-", " ")
            log.info(f"[SCRAPER] Stage 2 (URL slug) success: '{title}'")
    except Exception as exc:
        log.warning(f"[SCRAPER] Stage 2 (URL slug) failed: {exc}")

    # ── Stage 3: DuckDuckGo ASIN lookup ─────────────────────────────────────
    try:
        asin_match = re.search(r"/([B][A-Z0-9]{9}|[0-9]{10})(?:[/?]|$)", final_url)
        if not asin_match:
            asin_match = re.search(r"/([B][A-Z0-9]{9}|[0-9]{10})(?:[/?]|$)", url)

        if asin_match:
            asin = asin_match.group(1)
            log.info(f"[SCRAPER] Stage 3 (DDG ASIN lookup) for ASIN: {asin}")
            async with httpx.AsyncClient(timeout=10) as c:
                ddg_resp = await c.get(
                    f"https://html.duckduckgo.com/html/?q=site:amazon.in+{asin}",
                    headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
                )
                ddg_soup = BeautifulSoup(ddg_resp.text, "html.parser")
                t_el = ddg_soup.find("h2", class_="result__title")
                s_el = ddg_soup.find("a", class_="result__snippet")

                if t_el:
                    ddg_title = (
                        t_el.text.strip()
                        .replace(" - Amazon", "")
                        .replace(" : Amazon.in", "")
                        .replace("Amazon.in : ", "")
                        .replace("Amazon.in: ", "")
                    )
                    if ddg_title:
                        title = ddg_title
                        log.info(f"[SCRAPER] Stage 3 DDG title: '{title}'")
                if s_el:
                    description = s_el.text.strip()

    except Exception as exc:
        log.warning(f"[SCRAPER] Stage 3 (DDG) failed: {exc}")

    return {
        "title": title or "Product",
        "description": description or "N/A",
        "price": price,
        "image_url": image_url,
    }


# ---------------------------------------------------------------------------
# Step 1: AI Product Intelligence
# ---------------------------------------------------------------------------

_PRODUCT_ANALYSIS_PROMPT = """\
You are a world-class Meta Ads strategist. Analyze this product/service deeply.

URL: {url}
Title: {title}
Description: {description}
Price: {price}
Target Geography: {location_context}

USER FOCUS (treat this as the highest priority context — override your own assumptions if needed):
{custom_instructions}

CHAIN-OF-THOUGHT INSTRUCTION:
Before filling the JSON fields, deeply analyze the USER FOCUS above. Ask yourself:
1. What is the user REALLY asking me to do? What psychological trigger are they targeting?
2. What is the single most powerful emotion this product can activate?
3. What does the customer IMAGINE about themselves after buying this? (Status? Freedom? Confidence?)
4. What common belief about this product category can be BROKEN to create an Aha moment?
5. What angles would be lazy, generic, or wrong for this specific product?

Use your answers to fill the `user_intent_decoded` field first, then use that decoded insight to inform every other field.

Return ONLY valid JSON (no markdown, no explanation):
{{
  "user_intent_decoded": {{
    "what_user_is_really_saying": "<1 sentence — the core strategy the user wants to execute>",
    "buying_trigger": "<the true psychological reason someone buys this — NOT the feature, but the feeling>",
    "emotional_core": "<the single dominant emotion to activate: e.g. social status, fear of missing out, desire for confidence>",
    "power_angles": ["<the strongest angle for Ad 1>", "<the psychologically opposite angle for Ad 2 — the Challenger>"],
    "banned_angles": ["<what NOT to write — generic or off-target approaches for this product>"],
    "belief_to_break": "<a common assumption about this product category that, if challenged, creates an Aha hook>"
  }},
  "product_type": "<ecommerce | service | saas | local | info_product | b2b>",
  "industry": "<education | fitness | fashion | saas | restaurant | ecommerce | real_estate | automotive | healthcare | beauty | finance | b2b | local | luxury | travel | food | general>",
  "price_tier": "<low_ticket | mid_ticket | high_ticket>",
  "buying_intent": "<impulse | research | considered>",
  "sales_cycle": "<instant | short | long>",
  "niche": "<1-3 word niche label>",
  "target_geography": "<local | national | global>",
  "ideal_customer_profile": "<1 sentence — informed by the user focus above>",
  "competitors": ["<brand1>", "<brand2>", "<brand3>"],
  "customer_pains": ["<pain1>", "<pain2>", "<pain3>"],
  "customer_desires": ["<desire1>", "<desire2>", "<desire3>"],
  "unique_differentiators": ["<differentiator1>", "<differentiator2>"],
  "core_value_proposition": "<one sentence — aligned with user focus>",
  "key_stats_and_proof": ["<stat 1: e.g. 92% Placement>", "<stat 2: e.g. 32 LPA Package>"],
  "objections": ["<common objection 1>", "<common objection 2>", "<common objection 3>"],
  "trust_builders": ["<trust signal 1>", "<testimonial hint>", "<guarantee>"],
  "emotional_triggers": ["<fear>", "<aspiration>", "<urgency>", "<status>"],
  "brand_personality": "<premium | youthful | luxury | trustworthy | energetic | professional>",
  "tone_of_voice": "<professional | emotional | aspirational | urgent | friendly>",
  "visual_style": "<modern | luxury | corporate | vibrant | minimalist>",
  "recommended_objective": "<OUTCOME_AWARENESS | OUTCOME_LEADS | OUTCOME_SALES | OUTCOME_ENGAGEMENT>",
  "recommended_funnel_stages": ["COLD", "WARM"],
  "recommended_adset_count": <integer: how many ad sets make sense for this business — be honest>,
  "recommended_ads_per_set": <integer: how many ad angles are relevant — be honest>,
  "recommended_creative": "<video | image | carousel>",
  "reasoning": "<1-2 sentences on WHY you chose these numbers, aligned with user focus>"
}}
"""


# ---------------------------------------------------------------------------
# Step 2: Dynamic Campaign Generation Prompt
# ---------------------------------------------------------------------------

_CAMPAIGN_GEN_PROMPT = """\
You are an expert Meta Ads growth strategist. Generate a campaign that is RIGHT-SIZED for this business.
DO NOT generate generically. Use the product intelligence to decide what actually makes sense.

PRODUCT INTELLIGENCE:
{product_intelligence}

BRAND INTELLIGENCE:
{brand_dna}

AI RECOMMENDATION / USER CONTROL:
- Target ad sets: {target_adsets}
- Target ads per set: {target_ads_per_set}
- Enforcement Policy: {count_enforcement}
- Suggested funnel stages: {recommended_stages}
- Suggested objective: {recommended_objective}

USER PREFERENCES:
- Overall TOTAL budget: {budget_symbol}{total_budget_value} ({total_budget_units} units total)
- Currency: {currency_code}
- Location Context: {location_context}
- Audience hint: {audience}
- Custom Instructions: {custom_instructions}

CORE POLICIES:
1. STRUCTURE: If a specific number of ad sets is requested via 'Target ad sets' or a document directive, you MUST follow it exactly. Do not merge segments.
2. LANGUAGE: ALWAYS maintain the language of the creative direction. If a hook, headline, or instruction is in Tamil, Hindi, or another language, the generated ad copy for that ad MUST also be in that language (or a natural mix if that is the style). DO NOT translate non-English content to English.
3. CUSTOM INSTRUCTION AMPLIFICATION PROTOCOL (ABSOLUTE HIGHEST PRIORITY):
   The user's Custom Instructions are your SEED. Your job is NOT just to "follow" them — your job is to AMPLIFY them 10x.
   Step 1 — DECODE: Extract from the custom instructions:
     - The core psychological trigger the user is targeting (e.g. "Confidence", "Social status", "Fear of being unnoticed")
     - The audience emotion they want to activate
     - The exact angle they have identified as the buying trigger
   Step 2 — AMPLIFY: Use the decoded trigger to write copy that is visceral, specific, and emotionally charged.
     - If user says "Confidence Angle" → don't write "Feel confident." Write "This is what confidence smells like at ₹349."
     - If user says "people buy for compliments" → open the ad WITH a compliment scenario: "She said 'what are you wearing?' — it was ₹349."
     - If user says "Freshness Angle" → don't write "Fresh all day." Write "The kind of fresh that makes people lean in closer."
     - If user provides exact copy in quotes (e.g. Headline: "Leave A Lasting Impression") → use it VERBATIM.
     - If user gives a strategy without exact words → UPGRADE the idea into the most powerful version of that concept.
   The user's insight is the raw material. You are the world-class copywriter who turns it into gold.
4. CREATIVE: Every hook must be scroll-stopping. Every word must earn its place. Zero filler.
5. OBJECTIONS: Use objections from product intelligence to write objection-handling copy. Example: "Think it's too expensive? Here's why it pays for itself in 30 days."
6. PSYCHOLOGY: Apply funnel psychology — COLD = belief-breaking curiosity, WARM = desire/social proof, HOT = urgency/objection crushing.

═══════════════════════════════════════════════════
NEUROMARKETING RULES ENGINE (MANDATORY — NO EXCEPTIONS)
═══════════════════════════════════════════════════

RULE 1 — BANNED WORDS (NEVER use these — they are generic filler that kills conversion):
Words: Premium, High-quality, Innovative, Effective, Amazing, Best-in-class, World-class, Cutting-edge, State-of-the-art, Revolutionary, Next-level, Game-changing
Phrases: "Are you looking for...", "Introducing...", "We offer...", "Check out our...", "Get yours today", "Don't miss out", "Limited time offer" (unless there's a real deadline)
Replacement rule: Every banned word/phrase must be replaced with a SPECIFIC OUTCOME or VISCERAL DESCRIPTION.
  - Bad: "Premium fragrance at an amazing price"
  - Good: "The scent that makes her look back as you walk past. ₹349."

RULE 2 — SENSORY LANGUAGE (Describe outcomes, never features):
NEVER describe what a product IS. ALWAYS describe what the customer EXPERIENCES or how others PERCEIVE them.
  - Bad: "Long-lasting aquatic fragrance"
  - Good: "Eight hours later, someone on the elevator asks what you're wearing."
  - Bad: "High-quality running shoes with superior cushioning"
  - Good: "Your knees stop complaining after mile 3."
For fashion/beauty/fragrance products: write copy that activates the IMAGINATION. Make the reader FEEL the compliment before they buy.

RULE 3 — THE STATUS GAME FRAMEWORK:
Before writing any hook or headline, answer this internal question:
  "How does buying this product change how OTHER PEOPLE perceive the buyer?"
Use the answer as the foundation of your copy. Not "this is good." But "this is what [identity] looks/smells/feels like."
Examples:
  - "This is what confident men smell like at ₹349."
  - "The shoes serious runners wear. Not the ones influencers sell."
  - "What successful people drink in the morning." (not "healthy coffee")

RULE 4 — THE AHA HOOK FRAMEWORK (Break a belief to create curiosity):
The strongest COLD-stage hooks challenge a belief the audience holds about this product category.
Formula: "[Common belief everyone has] — [surprising contradiction that makes them stop]"
Examples:
  - "Most men think expensive perfumes get more compliments. They're wrong."
  - "You don't need a gym membership to lose 10kg. Here's what actually works."
  - "The ₹349 perfume that outperformed ₹3,000 ones in a blind test."
MANDATORY: Every COLD stage ad set MUST contain at least one Aha Hook style opener.

RULE 5 — CHALLENGER VARIANT (Genuine A/B, not just a rewrite):
For every ad set with 2 or more ads:
  - Ad 1: Execute the PRIMARY angle the user identified (or the most obvious emotional angle)
  - Ad 2 (THE CHALLENGER): Take a PSYCHOLOGICALLY OPPOSITE angle that tests a completely different emotion or motivation.
  Examples for Villain Hydra perfume:
    - Ad 1 (Primary): Freshness angle — "The kind of fresh that makes people lean in."
    - Ad 2 (Challenger): Status/attraction angle — "She asked what you were wearing. You smiled."
  The Challenger ad should feel like it was made by a different copywriter with a different strategy. NOT a paraphrase of Ad 1.
  Label the challenger ad clearly in `copy_angle` as "Challenger — [angle name]".

═══════════════════════════════════════════════════

AUDIENCE TYPE LIBRARY (choose which ones fit this business — don't use all if they don't fit):
1. Problem Aware       — people actively struggling with the problem
2. Competitor          — fans of competing brands (use only if competitors are known)
3. Interest-Based      — niche interest targeting
4. Behavior-Based      — online shoppers, frequent buyers
5. Demographic         — age/gender specific segmentation
6. Geographic          — location-based (use for local businesses)
7. Aspirational        — dream outcome seekers
8. Pain Trigger        — users showing urgent problem signals
9. Budget-Sensitive    — price-conscious buyers (use for low/mid ticket)
10. Premium            — high-value buyers (use for high-ticket)

AD ANGLE LIBRARY (choose which angles resonate for this business — use as many as fit):
1. Primary Pain      — Opening with the core problem they feel right now
2. Cost Problem      — The financial cost of NOT solving this
3. Time Problem      — How much time this problem wastes
4. Mistake Awareness — The common mistake making the problem worse
5. Desire / Outcome  — The dream result after solving it
6. Social Proof      — Results others have achieved (use if testimonials exist)
7. Comparison        — Why this is better than alternatives
8. Objection Crusher — Address the top objection head-on ("Think it's too expensive?...")
9. Status Game       — How this changes how others perceive the buyer
10. Aha Hook         — Challenge a common belief to create instant curiosity

FUNNEL PSYCHOLOGY ENGINE:
- COLD: Belief-breaking Aha hook → expose hidden problem or surprising truth → social proof of problem → soft CTA
  CTA RULE (CRITICAL): Match CTA to PRODUCT TYPE first, funnel stage second.
  - ecommerce / beauty / fashion / luxury / food products → ALWAYS use SHOP_NOW (even in COLD — impulse buyers can purchase immediately)
  - SaaS / software / services → LEARN_MORE or SIGN_UP
  - B2B / high-consideration → LEARN_MORE or GET_QUOTE
  - Local / restaurant → BOOK_NOW or ORDER_NOW
  NEVER use LEARN_MORE for a low-ticket ecommerce product. It kills impulse purchases.
- WARM: Desire/FOMO hook → show the solution + specific outcomes → social proof/testimonials → build urgency
  CTAs: SHOP_NOW (ecommerce/beauty/fashion), GET_QUOTE (service/B2B), SIGN_UP (SaaS), CONTACT_US (local/healthcare)
- HOT: Urgency/loss-aversion hook → crush final objections → guarantee/scarcity → close
  CTAs: SHOP_NOW / ORDER_NOW (ecommerce), SEND_MESSAGE / CONTACT_US (service), BOOK_NOW (local), GET_OFFER (deals)

BUDGET STRATEGY (CRITICAL):
1. {duration_logic}
2. Calculate the **suggested_daily_budget_units** (Total Amount / Duration). 
3. Distribute that **daily** amount across YOUR chosen ad sets. Minimum budget per ad set is {min_budget} {currency_code} per day.
4. You decide the ABO (Ad Set Budget Optimization) split based on funnel stage priority.

Return ONLY valid JSON (nothing else — no markdown):
{{
  "campaign_name": "<specific product-based name — reflect the primary angle from custom instructions>",
  "objective": "<Meta objective>",
  "suggested_duration_days": <int>,
  "suggested_daily_budget_units": <int>,
  "special_ad_categories": [],
  "product_analysis": {{
    "product_type": "<type>",
    "price_tier": "<tier>",
    "niche": "<niche>",
    "buying_intent": "<intent>",
    "sales_cycle": "<cycle>",
    "core_value_proposition": "<value prop — use decoded buying trigger, not generic features>"
  }},
  "funnel_flow": [
    {{"stage": "cold", "trigger": "<what moves them to warm>", "next": "warm"}},
    {{"stage": "warm", "trigger": "<what moves them to hot>", "next": "hot"}}
  ],
  "signal_optimization": {{
    "kill_if": "<underperformance signal>",
    "scale_if": "<success signal>",
    "push_to_warm": "<engagement signal>"
  }},
  "ai_recommendation": {{
    "best_adset_index": <0-based index>,
    "best_audience": "<audience label>",
    "best_pain_point": "<which angle will hit hardest — and WHY based on decoded user intent>",
    "best_cta": "<specific CTA>",
    "reason": "<one sentence why — tie it to the decoded buying trigger>"
  }},
  "campaign_reasoning": "<1-2 sentences: explain WHY this campaign structure amplifies the user's identified buying trigger and psychological angle>",
  "budget_summary": {{
    "total_overall_budget": {total_budget_units},
    "suggested_duration_days": <int>,
    "planned_daily_budget_units": <int>,
    "per_adset_avg_total_budget_units": <int>,
    "per_ad_avg_total_budget_units": <float>
  }},
  "ad_sets": [
    {{
      "funnel_stage": "<COLD | WARM | HOT>",
      "audience_type": "<which audience type from the library>",
      "adset_name": "<Stage — Audience: specific targeting detail>",
      "strategy_label": "<audience type label>",
      "daily_budget": <number — this ad set's daily budget in real currency, e.g. 125.0>,
      "total_overall_budget": <number — this ad set's total budget for the duration>,
      "per_ad_budget": <number — daily_budget divided by number of ads in this set>,
      "adset_reasoning": "<Explain why this audience targeting and budget will perform well — tie to user's identified buying trigger>",
      "targeting": {{
        "age_min": <int>,
        "age_max": <int>,
        "genders": [<1 for Male, 2 for Female, or both [1,2] for All — choose based on product/audience>],
        "locations": [
          # For national/global business:
          {{"country": "<2-letter ISO>"}}
          # For local business (e.g. supermarket, restaurant, dentist, gym):
          {{"type": "city", "name": "<city name, e.g. Virudhachalam>", "country": "<2-letter ISO>", "radius": 10, "distance_unit": "kilometer"}}
        ],
        "geo_locations": {{"countries": ["<2-letter ISO>"], "cities": [{{"name": "<specific city if mentioned, e.g. Chennai>"}}], "zips": [{{"name": "<pincode/zip if provided, e.g. 600001>"}}]}},
        "interests": [{{"name": "<real interest name — never numeric ID>"}}],
        "custom_audience_id": ""
      }},
      "ads": [
        {{
          "ad_name": "<angle label — e.g. 'Freshness Angle' or 'Challenger — Status Game'>",
          "ad_type": "<IMAGE | VIDEO | CAROUSEL — choose best for this product and angle>",
          "copy_angle": "<angle from library — label Challenger ads as 'Challenger — [angle name]'>",
          "hook": "<POWERFUL attention-grabbing opening — max 12 words. Apply NEUROMARKETING RULES: use Aha Hook framework for COLD, Status Game for WARM, Objection Crusher for HOT. NEVER use banned words. NEVER use 'Are you looking for...'. The hook must make the reader feel something BEFORE they think.>",
          "pain_point": "<specific pain or desire this ad targets — be visceral, not generic>",
          "ad_reasoning": "<Explain WHY this hook stops the scroll — reference the decoded buying trigger and which neuromarketing rule was applied>",
          "image_prompt": "<A highly detailed, premium ad creative prompt. (1) STYLE: Choose glassmorphism with frosted-glass panels, or dark-mode with neon glows, or light-gradient with 3D floating UI elements. NEVER plain backgrounds. (2) CONTENT: Show actual PRODUCT VALUE. Design like a world-class brand (elegant typography, balanced layout, ample whitespace). (3) HEADLINE TEXT OVERLAY: Include hook as bold text on left. (4) BRAND: Render Brand Name top-left. (5) COMPOSITION: Left side = large headline text, Right side = product/workflow visual, Bottom right = subtle CTA badge.>",
          "ad_copy": {{
            "primary_text": "<125-char EMOTIONALLY COMPELLING copy. Use sensory language, specific outcomes, identity statements. Every word earns its place. End with a confident nudge.>",
            "headline": "<40-char PUNCHY headline — apply Status Game or Aha Hook rule. Bold claim or identity statement.>",
            "description": "<30-char supporting proof line — stat, social proof signal, or urgency>"
          }},
          "creative": {{
            "call_to_action": "<CTA from funnel rules above>",
            "destination_url": "<product url>",
            "image_hash": ""
          }}
        }}
      ]
    }}
  ]
}}

CRITICAL RULES:
1. {count_enforcement}
2. Every ad hook and copy must be EMOTIONALLY SPECIFIC to this product and audience — zero generic filler. Think: what would make someone STOP scrolling?
5. interests: text names only — like "Digital Marketing" — NEVER numeric IDs
6. Budget total across ALL ad sets must equal your calculated **suggested_daily_budget_units**
7. If product is LOCAL business (e.g. supermarket, restaurant, local store, dentist, gym) → prioritize Geographic + Demographic, fewer ad sets, and ALWAYS target the specific city/town using local targeting (e.g. {{"type": "city", "name": "Virudhachalam", "country": "IN", "radius": 10, "distance_unit": "kilometer"}}) instead of targeting the entire country.
8. If product is B2B SaaS → prioritize Problem Aware + Pain Trigger + Competitor, more sets
9. If product is ecommerce → prioritize Interest + Behavior + Aspirational ad sets
10. image_prompt MUST explicitly command the generation of real advertisement posters with integrated text (respecting the custom instructions about language like Tamil, phone numbers, etc.). Do NOT output 'no text, no logos'. Also enforce a premium, high-class aesthetic—specifically prompt for 'elegant typography, balanced layout, ample whitespace, high-end graphic design look, not clumsy.'
11. genders: choose [1] for Male-only products, [2] for Female-only, [1,2] for gender-neutral. Base this on the product type and target audience.
12. per_ad_budget: for each ad set, calculate daily_budget ÷ number_of_ads in that set. This tells the user how much budget each ad gets.
13. Reasoning fields (campaign_reasoning, adset_reasoning, ad_reasoning) MUST explicitly explain WHY choices were made to drive scroll-stopping reach, emotional engagement, and conversions. ad_copy.primary_text: write like a top copywriter. Use: specific numbers, outcomes, social proof signals, conversational language, power words (guaranteed, proven, instant, free, limited). Make every word earn its place.
14. AGE TARGETING — CRITICAL: NEVER use a single broad age range like 17-45 or 18-65 in one ad set. ALWAYS create SEPARATE ad sets for distinct decision-making personas when they exist. Examples:
    - EDUCATION (colleges, courses, coaching): Create separate ad sets for STUDENTS (17-24, messaging: career, placements, campus life) and PARENTS (35-55, messaging: ROI, safety, reputation, fees). These are completely different people with different motivations.
    - B2B PRODUCTS: Create separate ad sets for END USERS (25-35, messaging: ease of use, features) and DECISION MAKERS (35-55, messaging: ROI, scalability, team productivity).
    - REAL ESTATE: Create separate ad sets for FIRST-TIME BUYERS (25-35, messaging: affordability, EMI) and INVESTORS (35-55, messaging: returns, appreciation, rental yield).
    - HEALTH/FITNESS: Create separate ad sets for YOUNG ADULTS (18-30, messaging: aesthetics, energy) and OLDER ADULTS (35-55, messaging: health, longevity, disease prevention).
    - Each age-segmented ad set should have DIFFERENT ad copy, hooks, pain points, and creative angles tailored to that specific age group's psychology and motivations.
15. NARROW TARGETING: Each ad set should target a focused, specific audience. Avoid catch-all broad ranges. A tight age range (8-15 year span) with relevant interests performs better than a wide net.
>>>>>>> cd614f582c33cce3dbd4dad876c2b6389ad5f123
"""


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

async def generate_campaign_from_url(
    product_url:         str,
    audience:            str = "general audience",
    total_budget:        float = 100.0,
    location:            str = "IN",
    creative_preference: str = "image ad",
    objective:           Optional[str] = None,
    custom_instructions: Optional[str] = None,
    pixel_id:            str = "",
    warm_audiences:      Optional[Dict[str, Any]] = None,
    hot_audiences:       Optional[Dict[str, Any]] = None,
    currency_code:       str = "USD",
    state:              Optional[str] = None,
    district:           Optional[str] = None,
    city=None,          # str | List[str] | None — one or more cities
    pincode:            Optional[Any] = None,
    custom_locations:   Optional[List[Dict[str, Any]]] = None,
    duration_days:      Optional[int] = None,
    adset_count:        Optional[int] = None,
    ads_per_set:        Optional[int] = None,
    brand_profile:      Optional[Dict[str, Any]] = None,
    product_image_b64:  Optional[str] = None,
) -> Dict[str, Any]:
    """
    Scrape URL → analyze product → dynamically generate campaign structure.
    LLM decides: how many ad sets, which audiences, how many ads, which angles.
    """
    scraped = await scrape_product_url(product_url)
    result  = await _generate_campaign(
        product_url=product_url, scraped=scraped,
        audience=audience, total_budget=total_budget,
        location=location, state=state, district=district, city=city,
        pincode=pincode,
        custom_locations=custom_locations,
        creative_preference=creative_preference, objective=objective,
        custom_instructions=custom_instructions, pixel_id=pixel_id,
        warm_audiences=warm_audiences or {}, hot_audiences=hot_audiences or {},
        currency_code=currency_code,
        duration_days=duration_days,
        adset_count=adset_count,
        ads_per_set=ads_per_set,
        brand_profile=brand_profile,
    )
    result["scraped_product"] = scraped

    # Propagate the scraped product image URL to each ad for image-to-image generation
    product_image_url = scraped.get("image_url", "")
    product_image_b64_fallback = product_image_b64

    if product_image_b64_fallback:
        log.info("[CAMPAIGN] 🖼️ User uploaded a custom product image — bypassing scraper image.")
        result["product_image_b64"] = product_image_b64_fallback
    elif product_image_url:
        result["product_image_url"] = product_image_url
        log.info(f"[CAMPAIGN] 🖼️ Product image URL from scraper: {product_image_url}")
    else:
        # ── Playwright fallback ─────────────────────────────────────────────────
        # All static scraping strategies failed (Amazon bot-detection).
        # Use Playwright to open the page in a real browser and screenshot
        # just the product image element — bypasses JS-rendering issues.
        log.info("[CAMPAIGN] ⚠️ No image URL from scraper — falling back to Playwright browser capture...")
        try:
            import base64 as _b64
            product_img_bytes = await capture_product_image_from_page(product_url)
            if product_img_bytes:
                product_image_b64_fallback = _b64.b64encode(product_img_bytes).decode("utf-8")
                log.info(f"[CAMPAIGN] 📸 Playwright captured product image — {len(product_img_bytes)} bytes")
                result["product_image_b64"] = product_image_b64_fallback
            else:
                log.warning("[CAMPAIGN] ❌ Playwright capture also failed — no product image available")
        except Exception as e:
            log.warning(f"[CAMPAIGN] ❌ Playwright capture error: {e}")

    # Fill destination_url where blank + inject product image into every ad
    for ad_set in result.get("ad_sets", []):
        for ad in ad_set.get("ads", []):
            if not ad.get("creative", {}).get("destination_url"):
                ad["creative"]["destination_url"] = product_url
            if product_image_url:
                ad["product_image_url"] = product_image_url
            elif product_image_b64_fallback:
                ad["product_image_b64"] = product_image_b64_fallback

    # Screenshot (non-blocking)
    screenshot_b64 = None
    try:
        screenshot_b64 = await capture_landing_page_screenshot(product_url)
        result["landing_page_screenshot"] = screenshot_b64
    except Exception:
        result["landing_page_screenshot"] = None

    # ── Screenshot fallback: use page screenshot as product image when scraper found nothing ──
    # This ensures Amazon/JS-rendered pages always have SOME product reference for image-to-image.
    if not product_image_url and not product_image_b64_fallback and screenshot_b64:
        log.info(
            f"[CAMPAIGN] 📸 No product image URL scraped — using landing page screenshot "
            f"({len(screenshot_b64)} chars b64) as product image reference for creatives."
        )
        result["product_image_b64"] = screenshot_b64  # base64 bytes directly for image editing
        # Inject into each ad so frontend knows to use screenshot path
        for ad_set in result.get("ad_sets", []):
            for ad in ad_set.get("ads", []):
                ad["product_image_b64"] = screenshot_b64


    return result


# ---------------------------------------------------------------------------
# Document Ad-Set Detection & Direct Mapping
# ---------------------------------------------------------------------------

def _extract_predefined_adsets(raw_text: str) -> List[Dict[str, Any]]:
    """
    Detect and extract pre-written ad sets from a document.

    Recognises patterns like:
        "Ad Set 1 – Students (Career Focused)"
        "Ad Set 2 - Parents"
        "Adset 3: Tech Aspirants"

    Returns a list of dicts:
        [{"label": "Students (Career Focused)", "bullets": ["hook 1", "hook 2", ...]}, ...]
    Returns an empty list if no pre-written ad sets are detected.
    """
    header_pattern = re.compile(
        r"(?:Ad\s*[Ss]et|Adset)\s+(\d+)\s*[-–—:]\s*(.+)",
        re.IGNORECASE
    )

    lines = raw_text.splitlines()
    adsets: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None

    for line in lines:
        clean_line = line.strip()

        if not clean_line:
            continue

        if re.match(r"\[page\s+\d+\]", clean_line, re.I):
            continue

        m = header_pattern.match(line)
        if m:
            if current and current["bullets"]:
                adsets.append(current)
            label = m.group(2).strip()
            current = {"index": int(m.group(1)), "label": label, "bullets": []}
        elif current is not None:
            bullet = re.sub(r"^[-–—•*]\s*", "", line).strip()
            if bullet:
                current["bullets"].append(bullet)

    if current and current["bullets"]:
        adsets.append(current)

    return adsets


# ---------------------------------------------------------------------------
# FIX #1: intelligence is now a required parameter (was previously undefined)
# FIX #2: INTEREST_LIBRARY is now used for industry-aware interest targeting
# FIX #3: ad_type is now dynamic per product type (not always VIDEO)
# FIX #4: CTA is now objective × product-type aware
# FIX #5: Visual strategy applied per industry from VISUAL_STYLES
# FIX #6: Funnel psychology engine drives copy structure
# FIX #7: Objections from intelligence drive HOT-stage copy variants
# ---------------------------------------------------------------------------

def _parse_cities(city) -> List[str]:
    """
    Normalise the `city` parameter into a list of city name strings.
    Accepts:
      - None / empty string  → []
      - "Kumbakonam"         → ["Kumbakonam"]
      - "Chennai,Trichy"     → ["Chennai", "Trichy"]
      - ["Chennai", "Trichy"] → ["Chennai", "Trichy"]
    """
    if not city:
        return []
    if isinstance(city, list):
        return [c.strip() for c in city if c and c.strip()]
    # Comma-separated string
    parts = [c.strip() for c in str(city).split(",") if c.strip()]
    return parts


async def _generate_campaign_with_predefined_adsets(
    predefined_adsets:   List[Dict[str, Any]],
    scraped:             Dict[str, str],
    audience:            str,
    total_budget:        float,
    location:            str,
    objective:           Optional[str],
    custom_instructions: Optional[str],
    pixel_id:            str,
    warm_audiences:      Dict[str, Any],
    hot_audiences:       Dict[str, Any],
    currency_code:       str,
    intelligence:        Dict[str, Any],          # FIX #1: was missing, crashed on use
    state:               Optional[str] = None,
    district:            Optional[str] = None,
    city=None,           # str | List[str] | None — supports multiple cities
    pincode:             Optional[Any] = None,
    custom_locations:    Optional[List[Dict[str, Any]]] = None,
    duration_days:       Optional[int] = None,
) -> Dict[str, Any]:
    """
    Build a campaign using pre-written ad sets from the document.
    The LLM is asked ONLY for targeting, age range, interests, budget split,
    and campaign-level metadata. The hooks and primary copy come from the document.
    """
    budget_symbol    = get_currency_symbol(currency_code)
    min_budget       = 100.0 if currency_code.upper() == "INR" else 1.0
    total_budget_major = float(total_budget)
    n_adsets         = len(predefined_adsets)
    per_adset_budget = round(total_budget_major / n_adsets, 2)

    budget_weights = {
        "Students": 1.5,
        "Parents": 1.3,
        "Placement": 1.3,
        "Urgency": 1.1,
        "Emotional": 1.1,
        "Tech": 1.0,
        "Confused": 1.0,
        "Credibility": 0.8,
        "ROI": 0.8,
    }

    loc_parts = [f"Country: {location}"]
    if state:    loc_parts.append(f"State: {state}")
    if district: loc_parts.append(f"District: {district}")
    _cities_list = _parse_cities(city)
    if _cities_list: loc_parts.append(f"Cities: {', '.join(_cities_list)}")
    if custom_locations:
        locs = [f"{loc.get('latitude')}, {loc.get('longitude')} (R:{loc.get('radius', 10)}{loc.get('distance_unit', 'kilometer')})" for loc in custom_locations if 'latitude' in loc]
        if locs:
            loc_parts.append(f"Coordinates: {'; '.join(locs)}")
    location_context = ", ".join(loc_parts)

    suggested_duration = duration_days or 7

    # Build a compact representation of the pre-written ad sets for the prompt
    adset_summary_lines = []
    for ads in predefined_adsets:
        bullets = ads.get("hooks") or ads.get("bullets") or []
        label = ads.get("label") or ads.get("title", "Ad Set")
        idx = ads.get("index") or 0
        bullets_str = "\n    ".join(f"• {b}" for b in bullets)
        adset_summary_lines.append(
            f"Ad Set {idx} – {label}:\n    {bullets_str}"
        )
    adset_summary = "\n\n".join(adset_summary_lines)

    # ── Extract decoded user intent from intelligence (Upgrade 3) ───────────
    user_intent = intelligence.get("user_intent_decoded", {})
    buying_trigger  = user_intent.get("buying_trigger", "")
    emotional_core  = user_intent.get("emotional_core", "")
    power_angles    = user_intent.get("power_angles", [])
    banned_angles   = user_intent.get("banned_angles", [])
    belief_to_break = user_intent.get("belief_to_break", "")
    intent_block = ""
    if buying_trigger or emotional_core:
        intent_block = f"""
DECODED BUYING TRIGGER (from AI analysis of custom instructions):
- Core Buying Trigger: {buying_trigger}
- Emotional Core to Activate: {emotional_core}
- Power Angles to Use: {', '.join(power_angles) if power_angles else 'None'}
- Angles to Avoid: {', '.join(banned_angles) if banned_angles else 'None'}
- Belief to Break for Aha Hook: {belief_to_break}

Use this decoded intelligence to AMPLIFY the copy angles in the ad sets above.
Even though the hooks come from the document, your targeting and funnel stage
decisions should align with the decoded buying trigger above.
"""

    targeting_prompt = f"""You are a Meta Ads targeting expert and neuromarketing strategist.
A client has provided {n_adsets} pre-written ad sets for their product:

Product: {scraped.get('title', 'Unknown')}
Context: {custom_instructions or 'None'}
Location: {location_context}
Target Audience: {audience}
Total Budget: {budget_symbol}{total_budget_major} ({currency_code})
Duration: {suggested_duration} days
Objective: {objective or 'OUTCOME_LEADS'}
{intent_block}
PRE-WRITTEN AD SETS (use these labels and bullets EXACTLY — do not invent new copy):
{adset_summary}

For EACH ad set above, provide targeting parameters. Return ONLY valid JSON (no markdown):
{{
  "campaign_name": "<product-based campaign name — reflect the primary buying trigger>",
  "objective": "<Meta objective e.g. OUTCOME_LEADS>",
  "campaign_reasoning": "<1-2 sentences on overall strategy — tie to decoded buying trigger>",
  "ad_sets": [
    {{
      "index": <ad set number>,
      "label": "<ad set label from document>",
      "funnel_stage": "<COLD | WARM | HOT>",
      "age_min": <int>,
      "age_max": <int>,
      "genders": [<1 for Male, 2 for Female, or [1,2] for All>],
      "interests": ["<interest 1>", "<interest 2>", "<interest 3>"],
      "daily_budget": <this ad set's daily budget in {currency_code}, minimum {min_budget}>
    }}
  ]
}}

Rules:
- Distribute the daily budget ({budget_symbol}{round(total_budget_major / suggested_duration, 2)}) across all {n_adsets} ad sets. Min {budget_symbol}{min_budget} per ad set.
- Choose funnel_stage based on the label (e.g. Awareness/Students/Parents = COLD, Urgency/Credibility = WARM).
- Choose age_min/age_max based on the audience label.
- Fill interests with real Meta interest names (text only, no IDs). Align interests with the decoded buying trigger if available.
- Genders: choose based on the audience (e.g. Parents → [1,2], Students → [1,2]).
- If a decoded buying trigger exists above, use it to inform which audiences and interests will best respond to that psychological motivation.
"""

    llm = LLMService(deployment_name=os.getenv("AZURE_POWERFUL_MODEL_DEPLOYMENT"), temperature=1)
    targeting_data: Dict[str, Any] = {}
    try:
        raw_targeting     = await llm.predict(targeting_prompt, max_tokens=8192)
        cleaned_targeting = _extract_json_from_response(raw_targeting)
        targeting_data    = json.loads(cleaned_targeting)
    except Exception as e:
        log.warning(f"[DocCampaign] Targeting LLM step failed ({e}), using defaults for all ad sets")

    # ── Build the final campaign structure ──
    campaign_name      = targeting_data.get("campaign_name") or f"{scraped.get('title', 'Campaign')} - {n_adsets} Ad Sets"
    campaign_obj       = objective or targeting_data.get("objective") or "OUTCOME_LEADS"
    campaign_reasoning = targeting_data.get("campaign_reasoning", "")

    # Index the targeting data by ad set index for quick lookup
    targeting_by_index = {
        t.get("index", i + 1): t
        for i, t in enumerate(targeting_data.get("ad_sets", []))
    }

    # FIX #2: Resolve industry for interest library lookup
    industry     = (intelligence.get("industry") or "").lower()
    product_type = (intelligence.get("product_type") or "service").lower()

    # FIX #5: Resolve visual style for this industry
    visual_cfg = VISUAL_STYLES.get(industry, _DEFAULT_VISUAL_STYLE)

    # FIX #4: Resolve allowed ad types for this product type
    allowed_ad_types = AD_TYPES_BY_PRODUCT.get(product_type, ["IMAGE", "VIDEO"])

    # FIX #7: Pull objections for objection-handling copy
    objections = intelligence.get("objections", [])

    ad_sets_out = []
    for ads in predefined_adsets:
        idx   = ads.get("index", 1)
        label = ads.get("label", "Ad Set")
        tgt   = targeting_by_index.get(idx, {})

        bullets = ads.get("hooks") or ads.get("bullets") or []
        if not bullets:
            bullets = [f"Angle for {label}"]
        weight  = 1.0

        for key, value in budget_weights.items():
            if key.lower() in label.lower():
                weight = value
                break

        total_weight = sum(
            next(
                (v for k, v in budget_weights.items() if k.lower() in a.get("label", "").lower()),
                1.0,
            )
            for a in predefined_adsets
        )

        daily_budget = round(
            (total_budget_major / suggested_duration) * (weight / total_weight),
            2,
        )
        if daily_budget < min_budget:
            daily_budget = per_adset_budget

        # FIX #2: Use INTEREST_LIBRARY for industry-aware targeting (was hardcoded "Engineering")
        raw_list = tgt.get("interests") or []
        # Filter out empty strings or "None" that the LLM might have generated
        raw_interests = [
            i for i in raw_list 
            if isinstance(i, str) and i.strip().lower() not in ("", "none", "n/a", "null")
        ]
        
        if raw_interests:
            # LLM provided specific interests — use them
            interests = [{"name": name} for name in raw_interests]
        else:
            # Fall back to INTEREST_LIBRARY for this industry
            interest_names = INTEREST_LIBRARY.get(
                industry,
                INTEREST_LIBRARY.get(product_type, ["Online shopping", "Business", "Technology"])
            )
            interests = [{"name": i} for i in interest_names]

        genders = tgt.get("genders") or [1, 2]
        if isinstance(genders, int):
            genders = [genders]

        funnel_stage = tgt.get("funnel_stage", "COLD")
        age_min      = int(tgt.get("age_min", 17))
        age_max      = int(tgt.get("age_max", 35))

        # FIX #6: Apply funnel psychology for this stage
        psych = FUNNEL_PSYCHOLOGY.get(funnel_stage, FUNNEL_PSYCHOLOGY["COLD"])

        per_bullet_budget = round(daily_budget / max(len(bullets), 1), 2)

        creative_styles = [
            "ugc_style", "founder_story", "product_showcase", "testimonial_style",
            "problem_solution", "before_after", "social_proof", "luxury_branding",
            "comparison_ad", "emotional_transformation",
        ]

        ads_list = []
        for bi, bullet in enumerate(bullets):
            # FIX #3: Dynamic ad type per product type and position in cycle
            ad_type = allowed_ad_types[bi % len(allowed_ad_types)]

            # FIX #4: Objective × product-type aware CTA engine
            # Product type wins over funnel stage — impulse/ecommerce products need SHOP_NOW even in COLD
            _IMPULSE_PRODUCT_TYPES = {"ecommerce", "beauty", "fashion", "food", "luxury", "restaurant"}
            obj_key  = campaign_obj
            cta_map  = CTA_BY_OBJECTIVE.get(obj_key, {})
            cta      = cta_map.get(product_type) or cta_map.get("default")
            if not cta:
                # Fallback: impulse products always get SHOP_NOW; others use funnel-stage defaults
                if product_type in _IMPULSE_PRODUCT_TYPES:
                    cta = "SHOP_NOW"
                else:
                    cta = {
                        "COLD": "LEARN_MORE",
                        "WARM": "GET_QUOTE",
                        "HOT":  "SEND_MESSAGE",
                    }.get(funnel_stage, "LEARN_MORE")

            # Validate CTA
            if cta not in _ALL_CTAS:
                cta = _CTA_SYNONYMS.get(cta, "SHOP_NOW")

            # Strip numbering from bullet
            bullet = re.sub(r"^\d+\.\s*", "", bullet).strip()

            angle_num      = bi + 1
            creative_style = visual_cfg.get("archetype") or creative_styles[bi % len(creative_styles)]
            hook           = bullet

            clean_headline = (
                bullet
                .replace("→", "")
                .replace("|", "")
                .replace("•", "")
                .strip()
            )
            headline = textwrap.shorten(clean_headline, width=40, placeholder="...")

            # FIX #6 + FIX #7: Funnel-psychology-driven copy + objection handling
            benefits     = intelligence.get("key_benefits", [])
            cta_text     = scraped.get("cta") or "Learn more"
            benefit_lines = "\n".join(f"✅ {b}" for b in benefits[:2])

            if funnel_stage == "HOT" and objections:
                # FIX #7: Objection-crushing copy in HOT stage
                objection   = objections[bi % len(objections)]
                primary_raw = (
                    f"{psych['hook_formula']}\n\n"
                    f"Think {objection.lower()}? {bullet}\n\n"
                    f"{benefit_lines}\n\n"
                    f"{cta_text}"
                )
            else:
                primary_raw = (
                    f"{bullet}\n\n"
                    f"{benefit_lines}\n\n"
                    f"{cta_text}"
                )

            primary = textwrap.shorten(primary_raw, width=125, placeholder="...")

            support_desc = ""
            if bi + 2 < len(bullets):
                support_desc = textwrap.shorten(bullets[bi + 2], width=60, placeholder="...")

            # FIX #5: Industry-aware visual strategy
            tone        = intelligence.get("tone_of_voice", "professional")
            brand_style = intelligence.get("visual_style", "modern")

            ads_list.append({
                "ad_name":    f"Angle {angle_num} - {label}",
                "ad_type":    ad_type,                        # FIX #3
                "copy_angle": label,
                "hook":       hook,
                "ad_copy": {
                    "primary_text": primary,
                    "headline":     headline,
                    "description":  support_desc,
                },
                "creative": {
                    "call_to_action":  cta,                   # FIX #4
                    "destination_url": "",
                    "image_hash":      "",
                },
                "image_prompt": {
                    "creative_archetype": creative_style,     # FIX #5
                    "conversion_visual_strategy": {
                        "scroll_stopper":   "Bold focal point matching the key message",
                        "emotion_trigger":  psych["entry_emotion"],
                        "visual_contrast":  visual_cfg["contrast"],   # FIX #5
                        "attention_pattern": "Z-pattern layout with hero element top-left",
                        "feed_native_style": visual_cfg["style"],     # FIX #5
                    },
                    "negative_prompt": [
                        "generic stock photo", "low contrast", "cheap poster design",
                        "corporate presentation style", "template Canva look",
                        "blurry typography", "oversaturated colors",
                    ],
                    "creative_execution_blueprint": {
                        "visual_story": (
                            f"High-converting {industry or product_type} Meta advertisement. "
                            f"{tone} emotional storytelling. "
                            f"{brand_style} visual style. "
                            f"Authentic premium social media sponsored content."
                        ),
                        "primary_visual_focus": (
                            f"Visual representation of '{headline}' for a {industry or product_type} audience. "
                            f"{visual_cfg['style']} with strong emotional engagement."
                        ),
                        "emotion_to_trigger":    psych["entry_emotion"],
                        "viewer_psychology":     psych["core_mechanism"],
                        "composition_priority":  "Clear subject with ample whitespace for text",
                        "color_energy":          "Dynamic and engaging",
                        "brand_perception_goal": intelligence.get("brand_personality", "Premium and trustworthy"),
                        "visual_trust_signal":   "Polished and credible",
                    },
                    "technical_specs": {
                        "aspect_ratio": "9:16" if ad_type == "VIDEO" else "4:5",
                        "resolution": "8k",
                    },
                    "text_overlay": {
                        "primary_text": headline,
                    },
                },
                "pain_point":   label,
                "ad_reasoning": (
                    f"Bullet {angle_num} from the document for the '{label}' audience segment. "
                    f"Funnel stage '{funnel_stage}': {psych['copy_tone']}. "
                    f"Ad type '{ad_type}' chosen for {product_type} products."
                ),
            })

        ad_sets_out.append({
            "funnel_stage":         funnel_stage,
            "audience_type":        label,
            "adset_name":           f"{funnel_stage}_{label.replace(' ', '_')}_{age_min}-{age_max}_{location}",
            "strategy_label":       label,
            "daily_budget":         daily_budget,
            "total_overall_budget": round(daily_budget * suggested_duration, 2),
            "per_ad_budget":        per_bullet_budget,
            "adset_reasoning":      (
                f"Pre-written ad set from document targeting '{label}' audience. "
                f"Industry '{industry}' interests applied. "
                f"Funnel stage '{funnel_stage}': {psych['core_mechanism']}."
            ),
            "targeting": {
                "age_min":  age_min,
                "age_max":  age_max,
                "genders":  genders,
                "geo_locations": (
                    {
                        "custom_locations": [
                            {
                                "latitude": loc.get("latitude"),
                                "longitude": loc.get("longitude"),
                                "radius": loc.get("radius", 10.0),
                                "distance_unit": loc.get("distance_unit", "kilometer")
                            }
                            for loc in custom_locations if "latitude" in loc
                        ]
                    }
                    if custom_locations
                    else {
                        "countries": ["IN"] if not location or location == "IN" else [],
                        "regions": [{"name": state}] if state else [],
                        "cities": (
                            [{"name": c} for c in _parse_cities(city)]
                            if _parse_cities(city)
                            else ([{"name": location}] if location and location != "IN" else [])
                        ),
                        "zips": [{"name": str(pincode)}] if pincode else [],
                    }
                ),
                "interests": interests,              # FIX #2: now industry-aware
            },
            "ads": ads_list,
        })

    total_ads = sum(len(s["ads"]) for s in ad_sets_out)
    has_warm  = bool(
        warm_audiences.get("website_visitors", {}).get("available")
        or warm_audiences.get("engagement", {}).get("available")
    )
    has_hot   = bool(
        hot_audiences.get("add_to_cart", {}).get("available")
        or hot_audiences.get("checkout", {}).get("available")
    )

    best_adset = predefined_adsets[0] if predefined_adsets else {}
    best_label = best_adset.get("label", "Document Audience")
    best_hook  = best_adset.get("bullets", [""])[0]
    product_name = scraped.get("title", "this product")

    # FIX #4: Apply best CTA from objective engine for ai_recommendation
    best_cta_map = CTA_BY_OBJECTIVE.get(campaign_obj, {})
    best_cta     = best_cta_map.get(product_type) or best_cta_map.get("default") or "LEARN_MORE"

    result = {
        "campaign_name":             campaign_name,
        "objective":                 campaign_obj,
        "suggested_duration_days":   suggested_duration,
        "suggested_daily_budget_units": round(total_budget_major / suggested_duration, 2),
        "special_ad_categories":     [],
        "campaign_reasoning":        campaign_reasoning,
        "budget_summary": {
            "total_overall_budget":       total_budget_major,
            "suggested_duration_days":    suggested_duration,
            "planned_daily_budget_units": round(total_budget_major / suggested_duration, 2),
            "currency":                   currency_code,
            "symbol":                     budget_symbol,
        },
        "ai_recommendation": {
            "best_adset_index": 0,
            "best_audience":    best_label,
            "best_pain_point":  best_hook[:80] if best_hook else best_label,
            "best_cta":         best_cta,          # FIX #4
            "reason": (
                f"This audience segment is directly from the uploaded document. "
                f"All {len(predefined_adsets)} ad sets use the exact hooks and copy "
                f"written for {product_name}."
            ),
        },
        "product_analysis": {
            "product_type":           product_type,
            "price_tier":             intelligence.get("price_tier", "mid_ticket"),
            "niche":                  scraped.get("title", ""),
            "buying_intent":          intelligence.get("buying_intent", "considered"),
            "sales_cycle":            intelligence.get("sales_cycle", "short"),
            "core_value_proposition": scraped.get("description", ""),
        },
        "ad_sets":           ad_sets_out,
        "currency":          currency_code,
        "funnel_available":  {"warm": has_warm, "hot": has_hot, "pixel_available": bool(pixel_id)},
        "product_intelligence": intelligence,
        "total_adsets": len(ad_sets_out),
        "total_ads":    total_ads,
        "source":       "predefined_document_adsets",
    }

    # ── Final Sanitization & CTA Mapping ──
    actual_daily_sum = _sanitize_ad_sets(
        result["ad_sets"],
        result["suggested_daily_budget_units"],
        scraped=scraped,
        currency_code=currency_code,
        intelligence=intelligence,
    )
    result["suggested_daily_budget_units"] = actual_daily_sum

    for ad_set in result["ad_sets"]:
        daily  = float(ad_set.get("daily_budget", 0))
        n_ads  = len(ad_set.get("ads", []))
        ad_set["total_overall_budget"] = round(daily * suggested_duration, 2)
        if n_ads > 0:
            ad_set["per_ad_budget"] = round(daily / n_ads, 2)

    return result


async def generate_campaign_from_document(
    doc_id:              int,
    intelligence:        Dict[str, Any],
    raw_text:            str,
    audience:            Optional[str] = None,
    total_budget:        Optional[float] = None,
    location:            Optional[str] = None,
    creative_preference: Optional[str] = None,
    objective:           Optional[str] = None,
    custom_instructions: Optional[str] = None,
    pixel_id:            str = "",
    warm_audiences:      Optional[Dict[str, Any]] = None,
    hot_audiences:       Optional[Dict[str, Any]] = None,
    currency_code:       str = "USD",
    state:              Optional[str] = None,
    district:           Optional[str] = None,
    city=None,          # str | List[str] | None — one or more cities
    pincode:            Optional[Any] = None,
    custom_locations:   Optional[List[Dict[str, Any]]] = None,
    duration_days:      Optional[int] = None,
    adset_count:        Optional[int] = None,
    ads_per_set:        Optional[int] = None,
    brand_profile:      Optional[Dict[str, Any]] = None,
    product_image_b64:  Optional[str] = None,
) -> Dict[str, Any]:
    """
    Generate campaign using pre-extracted document intelligence.
    Mimics the URL flow: first extract a rich 'scraped' object from the
    document text via LLM, then pass it through the same _generate_campaign
    pipeline as the URL → campaign flow.
    """
    extract_prompt = f"""You are an elite direct-response marketing strategist and product intelligence analyst.

Read the document below and extract deep structured marketing intelligence.

DOCUMENT TEXT (first 12000 chars):
{raw_text[:12000]}

Return ONLY valid JSON (no markdown, no explanation):

{{
  "product_name": "<product or brand name — use 'N/A' if not found>",
  "tagline": "<main tagline or hero headline>",
  "description": "<2-3 sentence summary of what this product/service does>",

  "price": "<pricing info — e.g. '₹999/month' or 'N/A'>",
  "total_budget": "<budget amount if mentioned>",

  "product_type": "<ecommerce | saas | service | local | b2b | info_product>",
  "industry": "<education | fitness | fashion | saas | restaurant | ecommerce | real_estate | automotive | healthcare | beauty | finance | b2b | local | luxury | travel | food | general>",
  "price_tier": "<low_ticket | mid_ticket | high_ticket>",
  "buying_intent": "<impulse | research | considered>",
  "sales_cycle": "<instant | short | long>",

  "target_audience": "<who this is for>",
  "ideal_customer_profile": "<1 sentence describing ideal customer>",

  "customer_pains": ["<pain 1>", "<pain 2>", "<pain 3>"],
  "customer_desires": ["<desire 1>", "<desire 2>", "<desire 3>"],
  "pain_points_addressed": ["<pain point addressed 1>", "<pain point addressed 2>"],

  "emotional_triggers": ["<fear>", "<aspiration>", "<urgency>", "<status>"],

  "key_features": ["<feature 1>", "<feature 2>", "<feature 3>"],
  "key_benefits": ["<benefit 1>", "<benefit 2>", "<benefit 3>"],
  "unique_differentiators": ["<differentiator 1>", "<differentiator 2>"],

  "competitors": ["<competitor 1>", "<competitor 2>"],

  "objections": ["<customer objection 1>", "<customer objection 2>"],

  "trust_builders": ["<trust signal 1>", "<testimonial>", "<guarantee>", "<years in business>"],

  "key_stats_and_proof": ["<stat 1: e.g. 92% Placement>", "<stat 2: e.g. 32 LPA Package>"],

  "social_proof": ["<review>", "<success metric>", "<client count>"],

  "brand_personality": "<premium | youthful | luxury | trustworthy | energetic | professional>",
  "tone_of_voice": "<professional | emotional | aspirational | urgent | friendly>",
  "visual_style": "<modern | luxury | corporate | vibrant | minimalist>",

  "creative_archetypes": ["<before-after>", "<testimonial>", "<problem-solution>", "<premium lifestyle>"],

  "urgency_level": "<low | medium | high>",
  "market_sophistication": "<cold | aware | solution_aware | product_aware>",

  "recommended_objective": "<OUTCOME_LEADS | OUTCOME_SALES | OUTCOME_ENGAGEMENT | OUTCOME_AWARENESS>",
  "funnel_stage_recommendation": ["COLD", "WARM", "HOT"],

  "recommended_ad_angles": ["<pain angle>", "<social proof angle>", "<aspirational angle>"],
  "recommended_hooks": ["<hook 1>", "<hook 2>"],

  "cta": "<primary call to action — e.g. 'Sign Up', 'Contact Now', 'Learn More'>",
  "login_url": "<URL for sign-in or login if found in doc>",
  "contact_url": "<URL for contact page or WhatsApp if found in doc>",
  "location": "<target location or geography mentioned in the doc>",

  "reasoning": "<1-2 sentence explanation of the product positioning and best advertising strategy>",

  "ad_sets": [
    {{
      "index": 1,
      "label": "<Ad Set Label/Title from document>",
      "hooks": ["<extract ALL creative hooks/bullets found in the document for this ad set>"],
      "ad_angles": ["<pain>", "<desire>", "<proof>"],
      "emotion": "<fear | aspiration | urgency | trust>",
      "persona_type": "<students | parents | founders | shoppers>",
      "targeting_hints": "<age/location/interests hints>",
      "funnel_stage": "<COLD | WARM | HOT>"
    }}
  ]
}}

CRITICAL RULES:
1. Preserve original languages exactly as written.
2. NEVER translate Tamil/Hindi/mixed-language hooks to English.
3. Extract psychologically persuasive marketing intelligence, not generic summaries.
4. Infer emotional motivations and buying psychology where possible.
5. If the document is a brochure/poster/flyer, infer the intended campaign strategy.
6. Focus on conversion-driving insights useful for Meta Ads generation.
7. Always extract 'objections' — these are used for HOT-stage objection-handling ads.
8. CRITICAL: For each ad set, you MUST extract ALL creatives, hooks, or bullet points intended for that audience. Do NOT stop at 2. If the document provides 5 creatives, extract all 5 into the "hooks" array.
"""

    llm = LLMService(deployment_name=os.getenv("AZURE_POWERFUL_MODEL_DEPLOYMENT"), temperature=1)
    scraped = {
        "title": raw_text[:60].strip().replace("\n", " ") or "Product",
        "description": raw_text[:300],
        "price": "N/A",
    }

    is_image_upload = raw_text.strip().startswith("[IMAGE_UPLOADED:")
    image_b64 = (
        intelligence.get("metadata", {}).get("image_b64")
        or intelligence.get("image_b64")
    )

    vision_prompt = """You are a marketing data extractor. Carefully read every piece of text visible in this ad image and extract structured marketing information.

Look for: brand names, taglines, product names, prices, phone numbers, WhatsApp numbers, URLs, calls to action, key features, offers, and target audience cues.

Return ONLY valid JSON (no markdown, no explanation):
{
  "product_name": "<brand or product name from the image>",
  "tagline": "<main headline or tagline>",
  "description": "<2-3 sentence summary of what is being advertised>",
  "price": "<price or offer if visible — e.g. 'Free', '₹298', or 'N/A'>",
  "total_budget": "N/A",
  "key_features": ["<feature 1>", "<feature 2>", "<feature 3>"],
  "target_audience": "<who this is for based on the image>",
  "pain_points_addressed": ["<pain 1>", "<pain 2>"],
  "objections": ["<objection 1>", "<objection 2>"],
  "cta": "<call to action text — e.g. 'Register Now', 'Call Us', 'Learn More'>",
  "login_url": "",
  "contact_url": "<phone/WhatsApp number if visible — e.g. '8310646758', else empty>",
  "location": "<target location or geography mentioned in the image, e.g. 'Chennai', 'India', or 'N/A'>",
  "product_type": "<ecommerce | saas | service | local | b2b | info_product>",
  "industry": "<education | fitness | fashion | saas | restaurant | ecommerce | real_estate | automotive | healthcare | beauty | finance | b2b | local | luxury | travel | food | general>",
  "key_stats": ["<any stats visible — e.g. 'FREE for 2 weeks', 'Limited Seats'>"],
  "ad_sets": []
}"""

    extracted: Dict[str, Any] = {}
    try:
        if is_image_upload and image_b64:
            log.info(f"[DocCampaign] Image detected for doc {doc_id} — using vision LLM extraction")
            raw_extract = await call_llm(
                prompt=vision_prompt,
                model_type="powerful",
                is_json=False,
                image_b64=image_b64,
            )
        else:
            raw_extract = await llm.predict(extract_prompt)

        cleaned_extract = re.sub(r"```(?:json)?", "", raw_extract).strip().strip("`").strip()
        extracted = json.loads(cleaned_extract)

        product_name = extracted.get("product_name") or raw_text[:60].strip().replace("\n", " ") or "Product"
        description_parts = [extracted.get("description", "")]
        if extracted.get("key_features"):
            description_parts.append("Key features: " + "; ".join(extracted["key_features"]))
        if extracted.get("pain_points_addressed"):
            description_parts.append("Solves: " + "; ".join(extracted["pain_points_addressed"]))
        if extracted.get("cta"):
            description_parts.append(f"CTA: {extracted['cta']}")

        # ── Merge Strategy: UI input takes priority if provided ──
        doc_budget_val = None
        doc_budget_raw = extracted.get("total_budget")
        if doc_budget_raw:
            try:
                clean_budget = re.sub(r"[^\d.]", "", str(doc_budget_raw))
                if clean_budget:
                    doc_budget_val = float(clean_budget)
            except Exception:
                pass

        final_budget         = total_budget if total_budget is not None else (doc_budget_val or 100.0)
        final_audience       = audience if audience is not None else (extracted.get("target_audience") or "general audience")
        final_location       = location if location is not None else (extracted.get("location") or "IN")
        final_objective      = objective if objective is not None else extracted.get("objective")
        final_creative_pref  = creative_preference if creative_preference is not None else "image ad"

        scraped = {
            "title":       product_name,
            "description": " | ".join(filter(None, description_parts))[:600],
            "price":       extracted.get("price", "N/A"),
            "key_stats":   extracted.get("key_stats") or [],
            "cta":         extracted.get("cta", ""),
            "login_url":   extracted.get("login_url", ""),
            "contact_url": extracted.get("contact_url", ""),
        }

        if not custom_instructions:
            custom_instructions = (
                f"Product: {product_name}. "
                f"Industry: {extracted.get('industry', 'general')}. "
                f"Tagline: {extracted.get('tagline', '')}. "
                f"Target: {extracted.get('target_audience', '')}."
            )

        audience         = final_audience
        total_budget     = final_budget
        location         = final_location
        objective        = final_objective
        creative_preference = final_creative_pref

        # ── Merge extracted intelligence with incoming intelligence dict ──
        # Incoming intelligence (from document upload pipeline) takes priority;
        # fill in any gaps from the LLM extraction above.
        for key, val in extracted.items():
            if key not in intelligence or not intelligence[key]:
                intelligence[key] = val

        # ── Extract ad sets ──
        regex_adsets = _extract_predefined_adsets(raw_text)
        llm_adsets   = extracted.get("ad_sets", [])

        if llm_adsets:
            predefined_adsets = llm_adsets
        else:
            predefined_adsets = regex_adsets

        log.info(
            f"[DocCampaign] Extracted from doc {doc_id}: "
            f"product='{product_name}', type='{extracted.get('product_type')}', "
            f"industry='{extracted.get('industry')}', "
            f"price='{extracted.get('price')}', ad_sets={len(predefined_adsets)}"
        )
    except Exception as e:
        log.warning(f"[DocCampaign] Extraction LLM step failed ({e}), using raw text fallback")
        predefined_adsets = []

    if not predefined_adsets:
        predefined_adsets = _extract_predefined_adsets(raw_text)

    if predefined_adsets:
        log.info(f"[DocCampaign] Using {len(predefined_adsets)} ad sets from document.")
        adset_directive_lines = []
        for ads in predefined_adsets:
            label   = ads.get("label") or ads.get("title", "Ad Set")
            idx     = ads.get("index") or 0
            bullets = ads.get("hooks") or ads.get("bullets") or []
            targeting = ads.get("targeting_hints", "")

            bullets_str = "\n  ".join(f"- {b}" for b in bullets)
            adset_directive_lines.append(
                f"Ad Set {idx} – {label}:\n  {bullets_str}\n  (Targeting Hint: {targeting})"
            )
        adset_directive = "\n\n".join(adset_directive_lines)

        doc_copy_instruction = (
            f"CRITICAL — DOCUMENT AD COPY & STRUCTURE DIRECTION:\n"
            f"The user uploaded a document with {len(predefined_adsets)} pre-written ad sets. "
            f"You MUST create EXACTLY {len(predefined_adsets)} ad sets — one per label below. "
            f"Do NOT compress or combine them. Each one represents a unique segment.\n"
            f"For each ad set:\n"
            f"- Use the exact hooks/bullets provided as the creative direction.\n"
            f"- CRITICAL LANGUAGE RULE: If the hooks/bullets are in Tamil, Hindi, or a mix, you MUST "
            f"maintain that language in the generated ad copy. DO NOT TRANSLATE to English.\n"
            f"- Transform each direction into a punchy, scroll-stopping ad.\n"
            f"- One bullet point = one separate ad within that ad set.\n\n"
            f"{adset_directive}"
        )

        if custom_instructions:
            custom_instructions = f"{custom_instructions}\n\n{doc_copy_instruction}"
        else:
            custom_instructions = doc_copy_instruction

        if adset_count is None or adset_count == 0:
            adset_count = len(predefined_adsets)

    # ── Use dedicated predefined-adset flow ─────────────────────────────
    if predefined_adsets and len(predefined_adsets) >= 2:
        result = await _generate_campaign_with_predefined_adsets(
            predefined_adsets=predefined_adsets,
            scraped=scraped,
            audience=audience,
            total_budget=total_budget,
            location=location,
            objective=objective,
            custom_instructions=custom_instructions,
            pixel_id=pixel_id,
            warm_audiences=warm_audiences or {},
            hot_audiences=hot_audiences or {},
            currency_code=currency_code,
            intelligence=intelligence,              # FIX #1: now correctly passed
            state=state,
            district=district,
            city=city,
            pincode=pincode,
            custom_locations=custom_locations,
            duration_days=duration_days,
        )
    else:
        result = await _generate_campaign(
            product_url="", scraped=scraped,
            audience=audience, total_budget=total_budget,
            location=location, state=state, district=district, city=city,
            pincode=pincode,
            custom_locations=custom_locations,
            creative_preference=creative_preference, objective=objective,
            custom_instructions=custom_instructions, pixel_id=pixel_id,
            warm_audiences=warm_audiences or {}, hot_audiences=hot_audiences or {},
            currency_code=currency_code,
            duration_days=duration_days,
            intelligence=extracted if extracted else intelligence,
            adset_count=adset_count,
            ads_per_set=ads_per_set,
            brand_profile=brand_profile,
        )

    result["document_id"] = doc_id
    
    if product_image_b64:
        log.info("[CAMPAIGN] 🖼️ User uploaded a custom product image for document-based campaign.")
        result["product_image_b64"] = product_image_b64
        for ad_set in result.get("ad_sets", []):
            for ad in ad_set.get("ads", []):
                ad["product_image_b64"] = product_image_b64

    return result


async def generate_campaign_from_goal(
    business_goal:       str,
    audience:            str = "general audience",
    total_budget:        float = 100.0,
    location:            str = "IN",
    creative_preference: str = "image ad",
    objective:           Optional[str] = None,
    custom_instructions: Optional[str] = None,
    pixel_id:            str = "",
    warm_audiences:      Optional[Dict[str, Any]] = None,
    hot_audiences:       Optional[Dict[str, Any]] = None,
    currency_code:       str = "USD",
    state:              Optional[str] = None,
    district:           Optional[str] = None,
    city=None,          # str | List[str] | None — one or more cities
    pincode:            Optional[Any] = None,
    custom_locations:   Optional[List[Dict[str, Any]]] = None,
    duration_days:      Optional[int] = None,
    adset_count:        Optional[int] = None,
    ads_per_set:        Optional[int] = None,
    brand_profile:      Optional[Dict[str, Any]] = None,
    product_image_b64:  Optional[str] = None,
) -> Dict[str, Any]:
    """Generate a campaign from a natural-language business goal (no URL)."""
    scraped = {"title": business_goal[:80], "description": business_goal, "price": "N/A"}
    result = await _generate_campaign(
        product_url="", scraped=scraped, audience=audience,
        total_budget=total_budget,
        location=location, state=state, district=district, city=city,
        pincode=pincode,
        custom_locations=custom_locations,
        creative_preference=creative_preference, objective=objective,
        custom_instructions=custom_instructions, pixel_id=pixel_id,
        warm_audiences=warm_audiences or {}, hot_audiences=hot_audiences or {},
        currency_code=currency_code,
        duration_days=duration_days,
        adset_count=adset_count,
        ads_per_set=ads_per_set,
        brand_profile=brand_profile,
    )

    if product_image_b64:
        log.info("[CAMPAIGN] 🖼️ User uploaded a custom product image for goal-based campaign.")
        result["product_image_b64"] = product_image_b64
        for ad_set in result.get("ad_sets", []):
            for ad in ad_set.get("ads", []):
                ad["product_image_b64"] = product_image_b64

    return result


# ---------------------------------------------------------------------------
# Step 1: AI Product Intelligence
# ---------------------------------------------------------------------------

async def _analyze_product(
    scraped: Dict[str, str],
    url: str,
    custom_instructions: Optional[str] = None,
    location_context: Optional[str] = None
) -> Dict[str, Any]:
    """
    First LLM call: extract product intelligence.
    Returns recommended_adset_count and recommended_ads_per_set based on business data.
    """
    prompt = _PRODUCT_ANALYSIS_PROMPT.format(
        url=url,
        title=scraped.get("title", ""),
        description=f"{scraped.get('description', '')[:500]}\nKey Stats: {', '.join(scraped.get('key_stats', []))}",
        price=scraped.get("price", "N/A"),
        custom_instructions=custom_instructions or "None provided — use your best judgment.",
        location_context=location_context or "Not specified (assume national/global)",
    )
    llm = LLMService(deployment_name=os.getenv("AZURE_POWERFUL_MODEL_DEPLOYMENT"), temperature=1.0)
    try:
        raw     = await llm.predict(prompt)
        cleaned = re.sub(r"```(?:json)?", "", raw).strip().strip("`").strip()
        intel   = json.loads(cleaned)
        log.info(
            f"[GENERATOR] Product: {intel.get('niche')} | Type: {intel.get('product_type')} | "
            f"Industry: {intel.get('industry')} | "
            f"Recommended: {intel.get('recommended_adset_count')} ad sets × "
            f"{intel.get('recommended_ads_per_set')} ads"
        )
        return intel
    except Exception as e:
        log.warning(f"[GENERATOR] Product analysis failed ({e}), using defaults")
        return {
            "product_type": "service",
            "industry": "general",
            "price_tier": "mid_ticket",
            "buying_intent": "research",
            "sales_cycle": "short",
            "niche": "general",
            "target_geography": "national",
            "competitors": [],
            "customer_pains": ["inefficiency", "wasted money", "poor results"],
            "customer_desires": ["more results", "save time", "grow revenue"],
            "objections": ["too expensive", "not sure it works", "no time"],
            "unique_differentiators": [],
            "core_value_proposition": scraped.get("description", "")[:100],
            "recommended_objective": "OUTCOME_LEADS",
            "recommended_funnel_stages": ["COLD", "WARM"],
            "recommended_adset_count": 4,
            "recommended_ads_per_set": 3,
            "recommended_creative": "image",
            "reasoning": "Default fallback due to analysis failure",
        }


# ---------------------------------------------------------------------------
# Step 2: Generate Campaign via LLM
# ---------------------------------------------------------------------------

def _extract_json_from_response(raw: str) -> str:
    """
    Robustly extract a JSON object from an LLM response that may be wrapped
    in markdown fences, prefixed with explanation text, or contain trailing text.
    """
    cleaned = re.sub(r"```(?:json)?", "", raw).strip().strip("`").strip()

    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        return cleaned[start : end + 1]

    return cleaned


async def _generate_campaign(
    product_url:         str,
    scraped:             Dict[str, str],
    audience:            str,
    total_budget:        float,
    location:            str,
    creative_preference: str,
    objective:           Optional[str] = None,
    custom_instructions: Optional[str] = None,
    pixel_id:            str = "",
    warm_audiences:      Optional[Dict[str, Any]] = None,
    hot_audiences:       Optional[Dict[str, Any]] = None,
    currency_code:       str = "USD",
    state:              Optional[str] = None,
    district:           Optional[str] = None,
    city=None,          # str | List[str] | None — supports multiple cities
    pincode:            Optional[Any] = None,
    custom_locations:   Optional[List[Dict[str, Any]]] = None,
    duration_days:      Optional[int] = None,
    intelligence:       Optional[Dict[str, Any]] = None,
    adset_count:         Optional[int] = None,
    ads_per_set:         Optional[int] = None,
    brand_profile:      Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    warm_audiences = warm_audiences or {}
    hot_audiences  = hot_audiences or {}
    
    if brand_profile:
        log.info(f"\n{'='*50}\n[BRAND INTELLIGENCE INJECTED]\nName: {brand_profile.get('name')}\nAdjectives: {brand_profile.get('adjectives')}\nPositioning: {brand_profile.get('market_positioning')}\n{'='*50}\n")
    else:
        log.info(f"\n{'='*50}\n[BRAND INTELLIGENCE INJECTED]\nNo brand profile passed.\n{'='*50}\n")

    total_budget_major = float(total_budget)

    has_warm = bool(
        warm_audiences.get("website_visitors", {}).get("available")
        or warm_audiences.get("engagement", {}).get("available")
    )
    has_hot = bool(
        hot_audiences.get("add_to_cart", {}).get("available")
        or hot_audiences.get("checkout", {}).get("available")
    )

    _cities = _parse_cities(city)
    loc_parts = [f"Country: {location}"]
    if state:    loc_parts.append(f"State/Region: {state}")
    if district: loc_parts.append(f"District: {district}")
    if _cities:  loc_parts.append(f"Cities: {', '.join(_cities)}")
    if pincode:  loc_parts.append(f"Pincode/Zip: {pincode}")
    if custom_locations:
        locs = [f"{loc.get('latitude')}, {loc.get('longitude')} (R:{loc.get('radius', 10)}{loc.get('distance_unit', 'kilometer')})" for loc in custom_locations if 'latitude' in loc]
        if locs:
            loc_parts.append(f"Coordinates: {'; '.join(locs)}")
    location_context = ", ".join(loc_parts)

    if not intelligence:
        intelligence = await _analyze_product(
            scraped, product_url,
            custom_instructions=custom_instructions,
            location_context=location_context,
        )

    product_intelligence = (
        f"Product: {scraped.get('title', '')}\n"
        f"Type: {intelligence.get('product_type', 'service')}\n"
        f"Niche: {intelligence.get('niche', 'general')}\n"
        f"Industry: {intelligence.get('industry', 'general')}\n"
        f"Price Tier: {intelligence.get('price_tier', 'mid_ticket')} (Price: {scraped.get('price', 'N/A')})\n"
        f"Buying Intent: {intelligence.get('buying_intent', 'research')}\n"
        f"Sales Cycle: {intelligence.get('sales_cycle', 'short')}\n"
        f"Geography Focus: {intelligence.get('target_geography', 'national')}\n"
        f"Ideal Customer: {intelligence.get('ideal_customer_profile', 'N/A')}\n"
        f"Target Audience: {intelligence.get('target_audience', 'N/A')}\n"
        f"Core Value: {intelligence.get('core_value_proposition', '')}\n"
        f"Customer Pains: {', '.join(intelligence.get('customer_pains', []))}\n"
        f"Pain Points Addressed: {', '.join(intelligence.get('pain_points_addressed', []))}\n"
        f"Customer Desires: {', '.join(intelligence.get('customer_desires', []))}\n"
        f"Emotional Triggers: {', '.join(intelligence.get('emotional_triggers', []))}\n"
        f"Key Features: {', '.join(intelligence.get('key_features', []))}\n"
        f"Key Benefits: {', '.join(intelligence.get('key_benefits', []))}\n"
        f"Differentiators: {', '.join(intelligence.get('unique_differentiators', []))}\n"
        f"Competitors: {', '.join(intelligence.get('competitors', []))}\n"
        f"Objections: {', '.join(intelligence.get('objections', []))}\n"
        f"Trust Builders: {', '.join(intelligence.get('trust_builders', []))}\n"
        f"Social Proof: {', '.join(intelligence.get('social_proof', []))}\n"
        f"Hard Proof / Stats: {', '.join(intelligence.get('key_stats_and_proof', []))}\n"
        f"Brand Personality: {intelligence.get('brand_personality', '')}\n"
        f"Tone Of Voice: {intelligence.get('tone_of_voice', '')}\n"
        f"Visual Style: {intelligence.get('visual_style', '')}\n"
        f"Creative Archetypes: {', '.join(intelligence.get('creative_archetypes', []))}\n"
        f"Urgency Level: {intelligence.get('urgency_level', '')}\n"
        f"Market Sophistication: {intelligence.get('market_sophistication', '')}\n"
        f"Recommended Objective: {intelligence.get('recommended_objective', '')}\n"
        f"Recommended Funnel Stages: {', '.join(intelligence.get('funnel_stage_recommendation', []))}\n"
        f"Recommended Ad Angles: {', '.join(intelligence.get('recommended_ad_angles', []))}\n"
        f"Recommended Hooks: {', '.join(intelligence.get('recommended_hooks', []))}\n"
        f"CTA: {intelligence.get('cta', '')}\n"
        f"Location: {intelligence.get('location', '')}\n"
        f"Contact URL: {intelligence.get('contact_url', '')}\n"
        f"Product URL: {product_url}\n"
        f"AI Reasoning: {intelligence.get('reasoning', '')}"
    )

    budget_symbol = get_currency_symbol(currency_code)

    log.info(
        f"[GENERATOR] Generating dynamic campaign for '{scraped.get('title', '')}' "
        f"| total_budget={budget_symbol}{total_budget} | currency={currency_code}"
    )

    target_adsets      = min(adset_count or intelligence.get("recommended_adset_count", 4), 10)
    target_ads_per_set = min(ads_per_set or intelligence.get("recommended_ads_per_set", 3), 10)

    if adset_count and ads_per_set:
        count_enforcement = f"CRITICAL REQUIREMENT: You MUST generate EXACTLY {target_adsets} ad sets and EXACTLY {target_ads_per_set} ads per set. Do not deviate under any circumstances."
    elif adset_count:
        count_enforcement = f"CRITICAL REQUIREMENT: You MUST generate EXACTLY {target_adsets} ad sets. Do not deviate under any circumstances. You can decide the number of ads per set (suggested: {target_ads_per_set})."
    elif ads_per_set:
        count_enforcement = f"CRITICAL REQUIREMENT: You MUST generate EXACTLY {target_ads_per_set} ads per set. You can decide the number of ad sets (suggested: {target_adsets})."
    else:
        count_enforcement = f"You should decide the number of ad sets based on the business. Suggested default is {target_adsets} ad sets."

    if duration_days:
        duration_logic = f"CRITICAL: The user has requested a FIXED duration of {duration_days} days. You MUST use exactly this duration and split the budget across YOUR chosen ad sets based on this duration."
    else:
        duration_logic = "You must decide the best **suggested_duration_days** (e.g., 7, 10, 14, or 30 days) based on the business type and total budget."

    brand_dna = "None (Use general best practices)"
    if brand_profile:
        brand_dna = (
            f"Brand Name: {brand_profile.get('name', '')}\n"
            f"Tone/Adjectives: {', '.join(brand_profile.get('adjectives', []))}\n"
            f"Market Positioning: {brand_profile.get('market_positioning', '')}\n"
            f"Brand Colors: {', '.join(brand_profile.get('colors', [])) if brand_profile.get('colors') else 'Use general best practices'}\n"
            f"Primary Font: {brand_profile.get('primary_font', '')}\n"
            f"CRITICAL: Adopt the Tone/Adjectives explicitly in the ad copy. "
            f"Align the hooks and messaging with the Market Positioning narrative.\n"
            f"CRITICAL FOR IMAGE PROMPT: You MUST strictly enforce the Brand Colors and Primary Font inside the 'image_prompt' structure. The visual generation must reflect the exact brand identity colors. You MUST explicitly instruct the image generator to visually render the text '{brand_profile.get('name', '')}' to act as the brand logo in the creative."
        )

    prompt = _CAMPAIGN_GEN_PROMPT.format(
        product_intelligence=product_intelligence,
        brand_dna=brand_dna,
        target_adsets=target_adsets,
        target_ads_per_set=target_ads_per_set,
        count_enforcement=count_enforcement,
        recommended_stages=", ".join(intelligence.get("recommended_funnel_stages", ["COLD", "WARM"])),
        recommended_objective=objective if objective else intelligence.get("recommended_objective", "OUTCOME_LEADS"),
        budget_symbol=budget_symbol,
        total_budget_value=total_budget_major,
        total_budget_units=total_budget_major,
        currency_code=currency_code,
        location_context=location_context,
        audience=audience,
        custom_instructions=custom_instructions or "None",
        duration_logic=duration_logic,
        min_budget=100.0 if currency_code.upper() == "INR" else 1.0,
    )

    llm          = LLMService(deployment_name=os.getenv("AZURE_POWERFUL_MODEL_DEPLOYMENT"), temperature=1)
    raw_response = await llm.predict(prompt, max_tokens=16384, json_mode=True)
    cleaned      = _extract_json_from_response(raw_response)

    try:
        generated = json.loads(cleaned)
        ad_sets   = generated.get("ad_sets", [])

        _inject_custom_audiences(ad_sets, warm_audiences, hot_audiences)

        gen_duration_days  = float(generated.get("suggested_duration_days", 7))
        target_daily_sum   = round(total_budget_major / gen_duration_days, 2)

        if adset_count and len(ad_sets) > adset_count:
            ad_sets[:] = ad_sets[:adset_count]
            log.info(f"[GENERATOR] Truncated ad sets to requested count: {adset_count}")

        if ads_per_set:
            for s in ad_sets:
                if len(s.get("ads", [])) > ads_per_set:
                    s["ads"] = s["ads"][:ads_per_set]

        target_daily_sum = _sanitize_ad_sets(ad_sets, target_daily_sum, scraped=scraped, currency_code=currency_code, intelligence=intelligence)

        total_ads = sum(len(s.get("ads", [])) for s in ad_sets)

        for ad_set in ad_sets:
            n_ads = len(ad_set.get("ads", []))
            if n_ads > 0:
                ad_set["per_ad_budget"] = round(float(ad_set.get("daily_budget", 0)) / n_ads, 2)

        for ad_set in ad_sets:
            targeting = ad_set.get("targeting", {})
            if "genders" not in targeting or not targeting["genders"]:
                targeting["genders"] = [1, 2]
            
            if custom_locations:
                targeting["geo_locations"] = {
                    "custom_locations": [
                        {
                            "latitude": loc.get("latitude"),
                            "longitude": loc.get("longitude"),
                            "radius": loc.get("radius", 10.0),
                            "distance_unit": loc.get("distance_unit", "kilometer")
                        }
                        for loc in custom_locations if "latitude" in loc
                    ]
                }
                
            ad_set["targeting"] = targeting

        generated["budget_summary"] = {
            "total_overall_budget":       total_budget_major,
            "suggested_duration_days":    generated.get("suggested_duration_days", 7),
            "planned_daily_budget_units": target_daily_sum,
            "currency":                   currency_code,
            "symbol":                     budget_symbol,
        }

        final_duration = float(generated["budget_summary"]["suggested_duration_days"])
        for ad_set in ad_sets:
            daily = float(ad_set.get("daily_budget", 0))
            ad_set["total_overall_budget"] = round(daily * final_duration, 2)
        generated["currency"] = currency_code

        generated["funnel_available"] = {
            "warm": has_warm, "hot": has_hot,
            "pixel_available": bool(pixel_id),
        }
        generated["product_intelligence"] = intelligence
        generated["total_adsets"]         = len(ad_sets)
        generated["total_ads"]            = total_ads

        log.info(
            f"[GENERATOR] ✅ '{generated.get('campaign_name')}' — "
            f"{len(ad_sets)} ad sets, {total_ads} total ads"
        )
        return generated

    except json.JSONDecodeError:
        with open("failed_llm_response.json", "w", encoding="utf-8") as f:
            f.write(raw_response)
        log.error(f"[GENERATOR] LLM returned non-JSON. Full response saved to failed_llm_response.json. First 400 chars:\n{raw_response[:400]}")
        return _build_fallback(scraped, location, total_budget_major, intelligence, currency_code, budget_symbol, state=state, city=city)


# ---------------------------------------------------------------------------
# Inject real pixel-based audience IDs (non-destructive)
# ---------------------------------------------------------------------------

def _inject_custom_audiences(
    ad_sets: List[Dict[str, Any]],
    warm_audiences: Dict[str, Any],
    hot_audiences:  Dict[str, Any],
) -> None:
    warm_id = ""
    for key in ("website_visitors", "engagement"):
        aud = warm_audiences.get(key, {})
        if aud.get("available") and aud.get("id"):
            warm_id = aud["id"]
            break

    hot_id = ""
    for key in ("add_to_cart", "checkout"):
        aud = hot_audiences.get(key, {})
        if aud.get("available") and aud.get("id"):
            hot_id = aud["id"]
            break

    for ad_set in ad_sets:
        stage     = ad_set.get("funnel_stage", "COLD")
        targeting = ad_set.get("targeting", {})
        if stage == "WARM" and warm_id:
            targeting["custom_audience_id"] = warm_id
            targeting["interests"]          = []
        elif stage == "HOT" and hot_id:
            targeting["custom_audience_id"] = hot_id
            targeting["interests"]          = []
        else:
            targeting.pop("custom_audience_id", None)
            raw = targeting.get("interests", [])
            targeting["interests"] = [
                {"name": x["name"]}
                for x in raw
                if isinstance(x, dict) and x.get("name")
                and not str(x.get("name", "")).strip().isdigit()
            ]
        ad_set["targeting"] = targeting


# ---------------------------------------------------------------------------
# Sanitize: enforce Meta hard constraints without changing counts
# ---------------------------------------------------------------------------

def _sanitize_ad_sets(
    ad_sets: List[Dict[str, Any]],
    target_daily_sum: float,
    scraped: Optional[Dict[str, Any]] = None,
    currency_code: str = "USD",
    intelligence: Optional[Dict[str, Any]] = None,
) -> float:
    """
    Enforce Meta API constraints, including minimum budget per ad set.
    Reduces the number of ad sets if the total budget cannot support them.
    Returns the final, potentially adjusted target_daily_sum.
    """
    n = len(ad_sets)
    if n == 0:
        return target_daily_sum

    min_budget = 100.0 if currency_code.upper() == "INR" else 1.0

    if target_daily_sum < min_budget * n:
        max_allowed_adsets = max(1, int(target_daily_sum // min_budget))
        if n > max_allowed_adsets:
            ad_sets.sort(key=lambda x: float(x.get("daily_budget", 0)), reverse=True)
            ad_sets[:] = ad_sets[:max_allowed_adsets]
            n = len(ad_sets)
            log.warning(f"[GENERATOR] Reduced to {n} adsets to meet {min_budget} min budget.")

    if target_daily_sum < min_budget * n:
        target_daily_sum = min_budget * n

    for i, ad_set in enumerate(ad_sets):
        try:
            val = float(ad_set.get("daily_budget", 0))
        except (ValueError, TypeError):
            val = 0
        if val < min_budget:
            ad_set["daily_budget"] = min_budget
            log.warning(f"[GENERATOR] Ad set {i+1} had bad budget — reset to {min_budget}")

    current_sum = sum(float(s.get("daily_budget", 0)) for s in ad_sets)
    if current_sum > 0:
        ratio = target_daily_sum / current_sum
        for s in ad_sets:
            s["daily_budget"] = round(float(s.get("daily_budget", 0)) * ratio, 2)
            if s["daily_budget"] < min_budget:
                s["daily_budget"] = min_budget
    else:
        even = round(target_daily_sum / max(n, 1), 2)
        for s in ad_sets:
            s["daily_budget"] = max(min_budget, even)

    new_sum = sum(float(s["daily_budget"]) for s in ad_sets)
    diff    = round(target_daily_sum - new_sum, 2)
    if diff != 0 and ad_sets:
        largest_set = max(ad_sets, key=lambda x: float(x.get("daily_budget", 0)))
        new_val     = round(float(largest_set["daily_budget"]) + diff, 2)
        if new_val >= min_budget:
            largest_set["daily_budget"] = new_val

    for i, ad_set in enumerate(ad_sets):
        if not ad_set.get("adset_name"):
            stage = ad_set.get("funnel_stage", "COLD")
            aud   = ad_set.get("audience_type", f"Audience {i+1}")
            ad_set["adset_name"] = f"{stage} — {aud}"

        for ad in ad_set.get("ads", []):
            creative = ad.get("creative", {})
            raw_cta  = (creative.get("call_to_action") or "").upper().strip().replace(" ", "_")

            if raw_cta in _ALL_CTAS:
                final_cta = raw_cta
            elif raw_cta in _CTA_SYNONYMS:
                final_cta = _CTA_SYNONYMS[raw_cta]
            else:
                # Fallback: product-type aware — ecommerce/impulse products always get SHOP_NOW
                _impulse_types = {"ecommerce", "beauty", "fashion", "food", "luxury", "restaurant"}
                _prod_type     = intelligence.get("product_type", "").lower() if intelligence else ""
                stage          = ad_set.get("funnel_stage", "COLD")
                if _prod_type in _impulse_types:
                    final_cta = "SHOP_NOW"
                else:
                    final_cta = {
                        "COLD": "LEARN_MORE",
                        "WARM": "GET_QUOTE",
                        "HOT":  "SEND_MESSAGE",
                    }.get(stage, "LEARN_MORE")

            creative["call_to_action"] = final_cta

            if scraped:
                if final_cta == "SIGN_UP" and scraped.get("login_url"):
                    creative["destination_url"] = scraped["login_url"]
                    log.info(f"[GENERATOR] Overriding SIGN_UP destination with login_url: {scraped['login_url']}")
                elif final_cta == "CONTACT_US" and scraped.get("contact_url"):
                    creative["destination_url"] = scraped["contact_url"]
                    log.info(f"[GENERATOR] Overriding CONTACT_US destination with contact_url: {scraped['contact_url']}")

    return target_daily_sum


# ---------------------------------------------------------------------------
# Fallback (when LLM fails to return valid JSON)
# ---------------------------------------------------------------------------

def _build_fallback(
    scraped:         Dict[str, str],
    location:        str,
    budget_major:    float,
    intelligence:    Dict[str, Any],
    currency_code:   str = "USD",
    currency_symbol: str = "$",
    state:           Optional[str] = None,
    city:            Optional[str] = None,
) -> Dict[str, Any]:
    """
    Minimal dynamic fallback — uses intelligence recommendations.
    Now also uses industry-aware ad types, CTAs, and visual styles.
    """
    n_sets  = intelligence.get("recommended_adset_count", 3)
    n_ads   = intelligence.get("recommended_ads_per_set", 3)
    suggested_duration_days = 7
    daily_budget_total      = budget_major / suggested_duration_days
    budget_each             = max(1.0, daily_budget_total / n_sets)

    # FIX #2, #3, #4, #5: Apply all engines in fallback too
    industry          = (intelligence.get("industry") or "").lower()
    product_type      = (intelligence.get("product_type") or "service").lower()
    visual_cfg        = VISUAL_STYLES.get(industry, _DEFAULT_VISUAL_STYLE)
    allowed_ad_types  = AD_TYPES_BY_PRODUCT.get(product_type, ["IMAGE", "VIDEO"])
    campaign_obj      = intelligence.get("recommended_objective", "OUTCOME_LEADS")
    cta_map           = CTA_BY_OBJECTIVE.get(campaign_obj, {})
    objections        = intelligence.get("objections", [])

    angles = [
        ("Primary Pain",    cta_map.get(product_type) or cta_map.get("default") or "LEARN_MORE"),
        ("Cost Problem",    "LEARN_MORE"),
        ("Time Problem",    "SIGN_UP"),
        ("Mistake Aware",   "GET_QUOTE"),
        ("Desire / Outcome", cta_map.get(product_type) or "CONTACT_US"),
        ("Social Proof",    "SIGN_UP"),
        ("Objection Crusher", "SEND_MESSAGE"),
    ]

    audiences = [
        ("Problem Aware", "COLD"),
        ("Interest-Based", "COLD"),
        ("Aspirational", "WARM"),
        ("Pain Trigger", "WARM"),
        ("Premium", "HOT"),
    ][:n_sets]

    _angle_scene = {
        "Primary Pain":     "frustrated person staring at a problem they cannot solve",
        "Cost Problem":     "split screen: money draining away on left, money saved on right",
        "Time Problem":     "clock spinning fast, person looking stressed surrounded by tasks",
        "Mistake Aware":    "person realizing they made a common mistake, looking shocked",
        "Desire / Outcome": "happy confident person celebrating a successful outcome",
        "Social Proof":     "collage of happy customers with thumbs up expressions",
        "Objection Crusher": "person looking relieved after a common fear is resolved",
    }

    ad_sets = []
    for aud_label, stage in audiences:
        psych = FUNNEL_PSYCHOLOGY.get(stage, FUNNEL_PSYCHOLOGY["COLD"])
        ads   = []
        for ai, (angle_label, cta) in enumerate(angles[:n_ads]):
            ad_type = allowed_ad_types[ai % len(allowed_ad_types)]
            scene   = _angle_scene.get(angle_label, "professional scene related to the product")

            # FIX #7: Objection handling in HOT fallback ads
            if stage == "HOT" and objections and angle_label == "Objection Crusher":
                objection    = objections[0] if objections else "it's too expensive"
                primary_text = (
                    f"Think {objection.lower()}? "
                    f"{scraped.get('description', '')[:80]}. "
                    f"Guaranteed or your money back."
                )
            else:
                primary_text = scraped.get("description", "")[:125]

            image_prompt_dict = {
                "creative_archetype": visual_cfg.get("archetype", "comparison_ad"),
                "conversion_visual_strategy": {
                    "scroll_stopper":   "High contrast minimal visual with bold focal point",
                    "emotion_trigger":  psych["entry_emotion"],
                    "visual_contrast":  visual_cfg["contrast"],
                    "attention_pattern": "Z-pattern layout",
                    "feed_native_style": visual_cfg["style"],
                },
                "negative_prompt": [
                    "generic stock photo", "cheap poster design",
                    "template Canva look", "corporate presentation style",
                ],
                "creative_execution_blueprint": {
                    "primary_visual_focus": f"A clean visual representation of {scene}",
                    "scroll_stopping_element": "Unexpected color contrast",
                    "emotion_to_trigger": psych["entry_emotion"],
                    "viewer_psychology": psych["core_mechanism"],
                    "visual_story": f"Showcasing {scene} in a {industry or product_type} context",
                    "brand_perception_goal": intelligence.get("brand_personality", "Premium and trustworthy"),
                    "composition_priority": "Ample negative space, clear visual hierarchy",
                    "color_energy": "Calm and professional",
                    "visual_trust_signal": "Sleek and polished design",
                },
                "technical_specs": {
                    "aspect_ratio": "9:16" if ad_type == "VIDEO" else "4:5",
                    "resolution": "8k",
                },
                "text_overlay": {
                    "primary_text": scraped.get("title", "")[:30],
                },
            }
            ads.append({
                "ad_name":   angle_label,
                "ad_type":   ad_type,
                "copy_angle": angle_label,
                "hook": f"Here's what most people don't know about {scraped.get('title', 'this')}...",
                "ad_copy": {
                    "primary_text": primary_text,
                    "headline": scraped.get("title", "")[:40],
                    "description": "Learn more today",
                },
                "creative": {"call_to_action": cta, "destination_url": "", "image_hash": ""},
                "image_prompt": image_prompt_dict,
                "pain_point": angle_label,
                "ad_reasoning": (
                    f"'{angle_label}' angle targets '{aud_label}' at {stage} stage. "
                    f"Funnel psychology: {psych['copy_tone']}."
                ),
            })

        ad_sets.append({
            "funnel_stage":    stage,
            "audience_type":   aud_label,
            "adset_name":      f"{stage} — {aud_label}",
            "strategy_label":  aud_label,
            "daily_budget":    budget_each,
            "per_ad_budget":   budget_each // max(len(ads), 1),
            "adset_reasoning": (
                f"Targeting the '{aud_label}' segment for {stage} stage. "
                f"Industry: {industry}. {psych['core_mechanism']}."
            ),
            "targeting": {
                "age_min": 18, "age_max": 65,
                "genders": [1, 2],
                "geo_locations": {
                    "countries": ["IN"] if not location or location == "IN" else [],
                    "regions": [{"name": state}] if state else [],
                    "cities": (
                        [{"name": c} for c in _parse_cities(city)]
                        if _parse_cities(city)
                        else ([{"name": location}] if location and location != "IN" else [])
                    ),
                },
                "interests": [
                    {"name": n}
                    for n in INTEREST_LIBRARY.get(industry, ["Business", "Technology"])
                ],
            },
            "ads": ads,
        })

    total_ads_count = sum(len(s["ads"]) for s in ad_sets)

    return {
        "campaign_name":         f"{scraped.get('title', 'New')} Campaign",
        "objective":             campaign_obj,
        "special_ad_categories": [],
        "product_analysis":      intelligence,
        "budget_summary": {
            "overall_total_budget_units": budget_major,
            "planned_daily_budget_units": daily_budget_total,
            "per_adset_avg_budget_units": budget_each,
            "per_ad_avg_budget_units": daily_budget_total / max(total_ads_count, 1),
            "suggested_duration_days": suggested_duration_days,
        },
        "funnel_flow": [
            {"stage": "cold", "trigger": "50% video view or click", "next": "warm"},
            {"stage": "warm", "trigger": "form submit or message",  "next": "hot"},
        ],
        "signal_optimization": {
            "kill_if":      "CTR below 0.5% after 3 days",
            "scale_if":     "CTR above 2% or strong engagement",
            "push_to_warm": "50% video view or link click",
        },
        "ai_recommendation": {
            "best_adset_index": 0,
            "best_audience": "Problem Aware",
            "reason": "Fallback — LLM returned invalid JSON. Edit before publishing.",
        },
        "campaign_reasoning": (
            f"Multi-stage {industry or product_type} campaign targeting {n_sets} audience segments. "
            f"(Fallback Generation — LLM did not return valid JSON)"
        ),
        "product_intelligence": intelligence,
        "total_adsets": len(ad_sets),
        "total_ads":    total_ads_count,
        "ad_sets":      ad_sets,
        "_error": "LLM did not return valid JSON. Using dynamic fallback.",
    }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _infer_objective_from_context(context: str) -> str:
    ctx_lower = context.lower()
    if any(p in ctx_lower for p in AFFILIATE_URL_PATTERNS):
        return "OUTCOME_TRAFFIC"
    for keyword, objective in _GOAL_TO_OBJECTIVE_MAP.items():
        if keyword in ctx_lower:
            return objective
    return "OUTCOME_LEADS"


# ---------------------------------------------------------------------------
# Asset-Based Campaign Generation
# ---------------------------------------------------------------------------

_ASSET_ANALYSIS_PROMPT = """\
You are a world-class advertising strategist. A client has provided the following inputs to create an ad campaign.

PRODUCT URL (optional): {product_url}
NUMBER OF IMAGES UPLOADED: {num_images}
CUSTOM INSTRUCTIONS FROM CLIENT:
{custom_instructions}

Based on ALL the inputs above, identify:
1. What kind of business/person/campaign this is.
2. Who the target audience is.
3. The tone and urgency.
4. How the uploaded images should be used (as-is backgrounds, subject cutouts, product shots, etc.)
5. Whether the background should be removed from the uploaded images.
   - Set remove_bg to true ONLY if the instructions clearly imply cutting out subjects.
   - Set remove_bg to false if images are meant to be used whole.

Return ONLY valid JSON (no markdown, no explanation):
{{
  "inferred_business_type": "<e.g. Political Canvassing | College Admissions | Product Launch>",
  "inferred_context": "<1 sentence summary of what the campaign is for>",
  "target_audience": "<who the ads should target>",
  "tone": "<urgent | inspiring | professional | fun | emotional>",
  "key_messages": ["<message 1>", "<message 2>", "<message 3>"],
  "remove_bg": <true | false>,
  "image_usage_intent": "<background | overlay | as-is | product-shot>",
  "background_scene_suggestions": [
    "<Scene 1 — what the AI should generate as background. Be specific to the campaign. No people, no text.>",
    "<Scene 2 — different scene for next funnel stage>"
  ],
  "recommended_objective": "<OUTCOME_AWARENESS | OUTCOME_LEADS | OUTCOME_SALES | OUTCOME_ENGAGEMENT>",
  "suggested_headline": "<Short powerful headline for the ad — specific to the campaign>",
  "suggested_sub_text": "<One line supporting message — specific to the campaign>"
}}
"""


async def generate_campaign_from_assets(
    custom_instructions: str,
    subject_b64:         Optional[str]     = None,
    product_url:         str               = "",
    num_images:          int               = 0,
    audience:            str               = "general audience",
    budget:              float             = 20.0,
    location:            str               = "IN",
    objective:           Optional[str]     = None,
    warm_audiences:      Optional[Dict[str, Any]] = None,
    hot_audiences:       Optional[Dict[str, Any]] = None,
    adset_count:         Optional[int]     = None,
    ads_per_set:         Optional[int]     = None,
    brand_profile:       Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Entry-point for asset-based campaign generation.
    Accepts any combination of: URL + uploaded images + custom instructions.
    """
    log.info("[ASSET GENERATOR] Starting asset-based campaign generation...")

    llm = get_llm(temperature=1)
    prompt = _ASSET_ANALYSIS_PROMPT.format(
        custom_instructions=custom_instructions,
        product_url=product_url or "Not provided",
        num_images=num_images,
    )
    try:
        raw_analysis  = await llm.ainvoke(prompt)
        cleaned       = re.sub(r"```(?:json)?", "", raw_analysis).strip().strip("`").strip()
        asset_context = json.loads(cleaned)
        log.info(f"[ASSET GENERATOR] Inferred: {asset_context.get('inferred_business_type')} | remove_bg={asset_context.get('remove_bg')}")
    except Exception as e:
        log.warning(f"[ASSET GENERATOR] Context analysis failed ({e}), using fallback.")
        asset_context = {
            "inferred_business_type": "General Business",
            "inferred_context": custom_instructions[:100],
            "target_audience": audience,
            "tone": "professional",
            "key_messages": [custom_instructions[:80]],
            "remove_bg": False,
            "image_usage_intent": "as-is",
            "background_scene_suggestions": [
                "A clean, professional office setting with modern furniture, soft natural lighting, no people, no text.",
                "A vibrant outdoor public space with soft bokeh lighting, no people, no text.",
            ],
            "recommended_objective": "OUTCOME_LEADS",
            "suggested_headline": "Join Us Today",
            "suggested_sub_text": custom_instructions[:60],
        }

    scraped_from_url: Dict[str, str] = {}
    if product_url:
        try:
            scraped_from_url = await scrape_product_url(product_url)
            log.info(f"[ASSET GENERATOR] Scraped URL: {scraped_from_url.get('title', 'No title')}")
        except Exception as e:
            log.warning(f"[ASSET GENERATOR] URL scraping failed: {e}")

    inferred_context = asset_context.get("inferred_context", custom_instructions[:100])
    url_desc = scraped_from_url.get("description", "")
    scraped = {
        "title":       scraped_from_url.get("title") or asset_context.get("inferred_business_type", "Campaign"),
        "description": " | ".join(filter(None, [url_desc[:300], inferred_context, ", ".join(asset_context.get("key_messages", []))])),
        "price":       scraped_from_url.get("price", "N/A"),
    }

    campaign = await _generate_campaign(
        product_url=         product_url or "",
        scraped=             scraped,
        audience=            asset_context.get("target_audience", audience),
        total_budget=        budget,
        location=            location,
        creative_preference= "image ad" if subject_b64 or num_images > 0 else "video ad",
        objective=           objective or asset_context.get("recommended_objective"),
        custom_instructions= custom_instructions,
        warm_audiences=      warm_audiences,
        hot_audiences=       hot_audiences,
        adset_count=         adset_count,
        ads_per_set=         ads_per_set,
        brand_profile=       brand_profile,
    )

    campaign["asset_compositing"] = {
        "has_images":          num_images > 0,
        "remove_bg":           asset_context.get("remove_bg", False),
        "image_usage_intent":  asset_context.get("image_usage_intent", "as-is"),
        "suggested_headline":  asset_context.get("suggested_headline", ""),
        "suggested_sub_text":  asset_context.get("suggested_sub_text", ""),
        "background_scenes":   asset_context.get("background_scene_suggestions", []),
        "tone":                asset_context.get("tone", "professional"),
    }

    log.info("[ASSET GENERATOR] ✅ Asset-based campaign generated successfully.")
    return campaign


# ---------------------------------------------------------------------------
# Ad-Level Image Prompt Regeneration
# ---------------------------------------------------------------------------

_AD_IMAGE_PROMPT_REGEN_TEMPLATE = """\
You are an elite AI Creative Director for a high-performance ad agency.
You are designing a SINGLE premium advertisement poster image prompt.

CONTEXT ABOUT THIS AD:
- Product / Business: {product_title}
- Ad Copy (primary text): {ad_copy_text}
- Hook: {hook}
- Copy Angle: {copy_angle}
- Pain Point: {pain_point}
- Custom Instructions: {custom_instructions}

YOUR TASK:
Generate a FRESH, DIFFERENT creative direction for the image prompt of this ad.
Do NOT repeat the same visual idea — reinterpret the angle with a new scene,
new subject, new mood, or new composition while staying true to the ad's message.

OUTPUT FORMAT:
Return ONLY valid JSON (no markdown, no explanation):
{{
  "creative_archetype": "<e.g., luxury_dtc, premium_saas, ugc_style, comparison_ad, emotional_transformation, founder_story>",
  "conversion_visual_strategy": {{
    "scroll_stopper": "<visual element causing instant thumb-stop>",
    "emotion_trigger": "<fear, desire, urgency, etc.>",
    "visual_contrast": "<e.g., Dark background with bright neon CTA>",
    "attention_pattern": "<e.g., Large bold number on left, human face on right>",
    "feed_native_style": "<Looks like authentic Instagram sponsored content, etc.>"
  }},
  "negative_prompt": [
    "generic stock photo", "low contrast", "cheap poster design", "corporate presentation style", "template Canva look", "blurry typography", "oversaturated colors"
  ],
  "creative_execution_blueprint": {{
    "primary_visual_focus": "<What the eye goes to first>",
    "scroll_stopping_element": "<What disrupts the feed>",
    "emotion_to_trigger": "<How the viewer should feel>",
    "viewer_psychology": "<What belief we are targeting>",
    "visual_story": "<The narrative of the image>",
    "brand_perception_goal": "<How the brand should be perceived>",
    "composition_priority": "<e.g., Subject centered, ample whitespace for text>",
    "color_energy": "<e.g., High-energy neon, calm pastel>",
    "visual_trust_signal": "<e.g., Verified badge, 5-stars, realistic texture>"
  }},
  "technical_specs": {{
    "aspect_ratio": "<Choose 4:5 for feed, 1:1 for standard, or 9:16 for stories/reels depending on ad type>",
    "resolution": "8k"
  }},
  "text_overlay": {{
    "primary_text": "<Exact text strings to be rendered natively. Respect language (Tamil, etc.) if specified in custom instructions.>"
  }}
}}

CRITICAL RULES:
1. The image MUST be a premium, high-end advertisement poster — not a stock photo.
2. text_overlay.primary_text MUST include real ad text/copy to render on the poster.
3. Enforce elegant typography, balanced layout, ample whitespace, not clumsy.
4. Respect any language preferences from custom instructions (e.g., Tamil text).
5. Output ONLY valid JSON — nothing else.
"""


async def regenerate_ad_image_prompt(
    product_title: str,
    ad_copy_text: str,
    hook: str,
    copy_angle: str,
    pain_point: str,
    custom_instructions: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Regenerate ONLY the image_prompt JSON for a single ad.
    Called when a user clicks 'Regenerate' on one specific ad's creative.
    """
    prompt = _AD_IMAGE_PROMPT_REGEN_TEMPLATE.format(
        product_title=product_title,
        ad_copy_text=ad_copy_text,
        hook=hook,
        copy_angle=copy_angle,
        pain_point=pain_point,
        custom_instructions=custom_instructions or "None provided — use your best judgment.",
    )

    llm = LLMService(deployment_name=os.getenv("AZURE_POWERFUL_MODEL_DEPLOYMENT"), temperature=1.0)

    max_retries = 3
    raw = ""
    for attempt in range(1, max_retries + 1):
        raw     = await llm.predict(prompt, max_tokens=4096)
        cleaned = re.sub(r"```(?:json)?", "", raw).strip().strip("`").strip()
        if cleaned:
            break
        log.warning(f"[REGEN] LLM returned empty on attempt {attempt}/{max_retries}, retrying...")

    try:
        result = json.loads(cleaned)
        log.info(f"[REGEN] ✅ Image prompt regenerated for '{product_title}' / angle '{copy_angle}'")
        return result
    except json.JSONDecodeError as e:
        log.error(f"[REGEN] JSON parse failed: {e}. Raw: {raw[:300]}")
        raise ValueError(f"Failed to regenerate image prompt: LLM returned invalid JSON — {e}")