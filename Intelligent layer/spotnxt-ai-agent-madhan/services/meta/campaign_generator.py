# services/meta/campaign_generator.py
"""
AI Campaign Generator Service — Fully Dynamic Funnel Architecture v3

The LLM is the intelligence. It decides:
  - How many ad sets to create (based on business type and budget)
  - Which audience types to target (from a library, not all required)
  - How many ads per ad set (based on how many angles matter)
  - Which funnel stages are relevant (COLD / WARM / HOT)

The system provides:
  - A library of 10 possible audience types (LLM picks relevant ones)
  - A library of 5 possible ad angles (LLM picks relevant ones)
  - Product intelligence via Step 1 analysis
  - Budget guardrails (minimum per ad set)
  - Post-processing to enforce Meta constraints (no fake IDs, min budget)

Examples of dynamic output:
  - A local restaurant → 4 ad sets, 3 ads each (simple, local targeting)
  - A SaaS B2B tool → 8 ad sets, 5 ads each (complex, multi-angle)
  - An ecommerce store → 6 ad sets, 4 ads each (funnel retargeting)
"""

import json
import logging
import re
from typing import Any, Dict, List, Optional

from utils.currency import get_currency_symbol, get_currency_multiplier

import httpx
from bs4 import BeautifulSoup
import os

from services.llm import LLMService, get_llm
from services.llm_api import call_llm
from services.screenshot_service import capture_landing_page_screenshot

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
    "BOOK_TRAVEL", "GET_DIRECTIONS", "WATCH_VIDEO", "OPEN_LINK"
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
}


# ---------------------------------------------------------------------------
# Product Scraper
# ---------------------------------------------------------------------------

async def scrape_product_url(url: str) -> Dict[str, str]:
    """
    3-stage product scraper:
    1) Fast httpx scrape with real browser headers.
    2) URL path slug extraction (Amazon /Product-Name/dp/ASIN).
    3) DuckDuckGo ASIN lookup — bypasses Amazon CAPTCHA entirely.
    """
    import urllib.parse

    _GENERIC_AMAZON_TITLES = {"Amazon.in", "Amazon.com", "Amazon", ""}

    # ── Stage 1: Fast httpx scrape ───────────────────────────────────────────
    final_url = url
    title = ""
    description = ""
    price = "N/A"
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

        # Clean up Amazon-branded generic titles
        if title in _GENERIC_AMAZON_TITLES:
            title = ""

        if title:
            log.info(f"[SCRAPER] Stage 1 success: '{title}'")
            return {"title": title, "description": description or "N/A", "price": price}

    except Exception as exc:
        log.warning(f"[SCRAPER] Stage 1 (httpx) failed for {url}: {exc}")

    # ── Stage 2: Extract product name from URL path slug ─────────────────────
    # Amazon URLs look like: /Simple-Refreshing-Facewash-150ml/dp/B0XXXXX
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
    # Works even when Amazon serves a CAPTCHA — DDG is never blocked.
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

Return ONLY valid JSON (no markdown, no explanation):
{{
  "product_type": "<ecommerce | service | saas | local | info_product | b2b>",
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
3. CREATIVE: Focus on scroll-stopping hooks and benefit-driven copy.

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

FUNNEL LOGIC:
- COLD: awareness campaigns — Video Views, Reach, Engagement
  CTAs: LEARN_MORE, WATCH_MORE, SIGN_UP
- WARM: intent campaigns — Lead Gen, Messages, Landing Page
  CTAs: GET_QUOTE, SIGN_UP, CONTACT_US, SEND_MESSAGE
- HOT: conversion campaigns — close the sale / get action
  CTAs: SEND_MESSAGE, CONTACT_US, BOOK_NOW, GET_OFFER

BUDGET STRATEGY (CRITICAL):
1. {duration_logic}
2. Calculate the **suggested_daily_budget_units** (Total Amount / Duration). 
3. Distribute that **daily** amount across YOUR chosen ad sets. Minimum budget per ad set is {min_budget} {currency_code} per day.
4. You decide the ABO (Ad Set Budget Optimization) split based on funnel stage priority.

Return ONLY valid JSON (nothing else — no markdown):
{{
  "campaign_name": "<specific product-based name>",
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
    "core_value_proposition": "<value prop>"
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
    "best_pain_point": "<which angle will hit hardest>",
    "best_cta": "<specific CTA>",
    "reason": "<one sentence why>"
  }},
  "campaign_reasoning": "<1-2 sentences: explain why this overall campaign structure will gain reach, drive engagement, and why this strategy matters for this business>",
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
      "adset_reasoning": "<Explain why this specific audience targeting and budget will perform well and effectively engage this segment>",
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
        "interests": [{{"name": "<real interest name — never numeric ID>"}}],
        "custom_audience_id": ""
      }},
      "ads": [
        {{
          "ad_name": "<angle label>",
          "ad_type": "<IMAGE | VIDEO | CAROUSEL — choose best for this product>",
          "copy_angle": "<angle from library>",
          "hook": "<POWERFUL attention-grabbing opening — max 12 words. Must create instant curiosity, fear, desire or urgency. Think viral Facebook ad hook. NO generic openers like 'Are you looking for...'>",
          "ad_copy": {{
            "primary_text": "<125-char EMOTIONALLY COMPELLING copy. Use conversational tone, specific outcomes, numbers if possible. Speak directly to the audience's pain or desire. End with a nudge to act.>",
            "headline": "<40-char PUNCHY, benefit-driven headline — bold claim or strong promise>",
            "description": "<30-char supporting proof line — stat, testimonial teaser, or urgency>"
          }},
          "creative": {{
            "call_to_action": "<CTA from funnel rules above>",
            "destination_url": "<product url>",
            "image_hash": ""
          }},
          "image_prompt": {{
            "visual_dna": {{
              "subject_description": "<Describe the person or main subject>",
              "wardrobe": "<Specific clothing>",
              "action_or_expression": "<What they are doing or feeling>"
            }},
            "environment": {{
              "setting": "<Describe the background/scene>",
              "lighting_atmosphere": "<e.g., bright, moody, cinematic>",
              "color_palette": "<Colors that match the brand/niche>"
            }},
            "composition": {{
              "framing": "<e.g., wide shot, close up, eye-level>",
              "aesthetic_style": "<e.g., premium high-end advertisement poster, minimalist, corporate>",
              "layout_rules": "<e.g., ample negative space, rule of thirds, not clumsy>"
            }},
            "text_overlay": {{
              "primary_text": "<Exact text strings to be rendered natively. DO NOT ignore Tamil if requested.>",
              "typography_style": "<e.g., elegant sans-serif, bold clear font>"
            }},
            "technical_specs": {{
              "aspect_ratio": "16:9",
              "resolution": "8k"
            }},
            "detailed_summary": "<A highly descriptive, human-readable summary of how the image will look, feel, and the story it will tell.>"
          }},
          "pain_point": "<specific pain this ad targets>",
          "ad_reasoning": "<Explain WHY this hook/angle will stop the scroll, trigger emotion, drive clicks and leads for this specific audience>"
        }}
      ]
    }}
  ]
}}

CRITICAL RULES:
1. {count_enforcement}
2. Every ad hook and copy must be EMOTIONALLY SPECIFIC to this product and audience — zero generic filler. Think: what would make someone STOP scrolling?
3. Hooks must create instant curiosity, fear-of-missing-out, or desire — not just describe the product
4. Competitor ad set: only include if you know real competitor names
5. interests: text names only — like "Digital Marketing" — NEVER numeric IDs
6. Budget total across ALL ad sets must equal your calculated **suggested_daily_budget_units**
7. If product is LOCAL business (e.g. supermarket, restaurant, local store, dentist, gym) → prioritize Geographic + Demographic, fewer ad sets, and ALWAYS target the specific city/town using local targeting (e.g. {"type": "city", "name": "Virudhachalam", "country": "IN", "radius": 10, "distance_unit": "kilometer"}) instead of targeting the entire country.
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
    city:               Optional[str] = None,
    duration_days:      Optional[int] = None,
    adset_count:        Optional[int] = None,
    ads_per_set:        Optional[int] = None,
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
        creative_preference=creative_preference, objective=objective,
        custom_instructions=custom_instructions, pixel_id=pixel_id,
        warm_audiences=warm_audiences or {}, hot_audiences=hot_audiences or {},
        currency_code=currency_code,
        duration_days=duration_days,
        adset_count=adset_count,
        ads_per_set=ads_per_set,
    )
    result["scraped_product"] = scraped

    # Fill destination_url where blank
    for ad_set in result.get("ad_sets", []):
        for ad in ad_set.get("ads", []):
            if not ad.get("creative", {}).get("destination_url"):
                ad["creative"]["destination_url"] = product_url

    # Screenshot (non-blocking)
    try:
        result["landing_page_screenshot"] = await capture_landing_page_screenshot(product_url)
    except Exception:
        result["landing_page_screenshot"] = None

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
    # Match: "Ad Set N" or "Adset N" followed by optional separator and a label
    header_pattern = re.compile(
        r"(?:Ad\s*[Ss]et|Adset)\s+(\d+)\s*[-–—:]\s*(.+)",
        re.IGNORECASE
    )

    lines = raw_text.splitlines()
    adsets: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None

    for line in lines:
        line = line.strip()
        if not line:
            continue

        m = header_pattern.match(line)
        if m:
            # Save the previous ad set
            if current and current["bullets"]:
                adsets.append(current)
            label = m.group(2).strip()
            current = {"index": int(m.group(1)), "label": label, "bullets": []}
        elif current is not None:
            # Collect bullet lines under the current ad set header.
            # Accept lines starting with -, –, •, *, or plain text (not another header).
            bullet = re.sub(r"^[-–—•*]\s*", "", line).strip()
            if bullet:
                current["bullets"].append(bullet)

    # Don't forget the last one
    if current and current["bullets"]:
        adsets.append(current)

    return adsets


async def _generate_campaign_with_predefined_adsets(
    predefined_adsets: List[Dict[str, Any]],
    scraped:           Dict[str, str],
    audience:          str,
    total_budget:      float,
    location:          str,
    objective:         Optional[str],
    custom_instructions: Optional[str],
    pixel_id:          str,
    warm_audiences:    Dict[str, Any],
    hot_audiences:     Dict[str, Any],
    currency_code:     str,
    state:             Optional[str] = None,
    district:          Optional[str] = None,
    city:              Optional[str] = None,
    duration_days:     Optional[int] = None,
) -> Dict[str, Any]:
    """
    Build a campaign using pre-written ad sets from the document.
    The LLM is asked ONLY for targeting, age range, interests, budget split,
    and campaign-level metadata. The hooks and primary copy come from the document.
    """
    from utils.currency import get_currency_symbol, get_currency_multiplier
    budget_symbol  = get_currency_symbol(currency_code)
    min_budget     = 100.0 if currency_code.upper() == "INR" else 1.0
    total_budget_major = float(total_budget)
    n_adsets       = len(predefined_adsets)
    per_adset_budget = round(total_budget_major / n_adsets, 2)

    loc_parts = [f"Country: {location}"]
    if state:    loc_parts.append(f"State: {state}")
    if district: loc_parts.append(f"District: {district}")
    if city:     loc_parts.append(f"City: {city}")
    location_context = ", ".join(loc_parts)

    suggested_duration = duration_days or 7

    # Build a compact representation of the pre-written ad sets for the prompt
    adset_summary_lines = []
    for ads in predefined_adsets:
        bullets_str = "\n    ".join(f"• {b}" for b in ads["bullets"])
        adset_summary_lines.append(
            f"Ad Set {ads['index']} – {ads['label']}:\n    {bullets_str}"
        )
    adset_summary = "\n\n".join(adset_summary_lines)

    targeting_prompt = f"""You are a Meta Ads targeting expert.
A client has provided {n_adsets} pre-written ad sets for their product:

Product: {scraped.get('title', 'Unknown')}
Context: {custom_instructions or 'None'}
Location: {location_context}
Total Budget: {budget_symbol}{total_budget_major} ({currency_code})
Duration: {suggested_duration} days
Objective: {objective or 'OUTCOME_LEADS'}

PRE-WRITTEN AD SETS (use these labels and bullets EXACTLY — do not invent new copy):
{adset_summary}

For EACH ad set above, provide targeting parameters. Return ONLY valid JSON (no markdown):
{{
  "campaign_name": "<product-based campaign name>",
  "objective": "<Meta objective e.g. OUTCOME_LEADS>",
  "campaign_reasoning": "<1-2 sentences on overall strategy>",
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
- Fill interests with real Meta interest names (text only, no IDs).
- Genders: choose based on the audience (e.g. Parents → [1,2], Students → [1,2]).
"""

    llm = LLMService(deployment_name=os.getenv("AZURE_POWERFUL_MODEL_DEPLOYMENT"), temperature=1)
    targeting_data: Dict[str, Any] = {}
    try:
        raw_targeting = await llm.predict(targeting_prompt, max_tokens=8192)
        cleaned_targeting = _extract_json_from_response(raw_targeting)
        targeting_data = json.loads(cleaned_targeting)
    except Exception as e:
        log.warning(f"[DocCampaign] Targeting LLM step failed ({e}), using defaults for all ad sets")

    # ── Build the final campaign structure ──
    campaign_name  = targeting_data.get("campaign_name") or f"{scraped.get('title', 'Campaign')} - {n_adsets} Ad Sets"
    campaign_obj   = objective or targeting_data.get("objective") or "OUTCOME_LEADS"
    campaign_reasoning = targeting_data.get("campaign_reasoning", "")

    # Index the targeting data by ad set index for quick lookup
    targeting_by_index = {
        t.get("index", i + 1): t
        for i, t in enumerate(targeting_data.get("ad_sets", []))
    }

    ad_sets_out = []
    for ads in predefined_adsets:
        idx   = ads["index"]
        label = ads["label"]
        tgt   = targeting_by_index.get(idx, {})

        bullets      = ads["bullets"]
        daily_budget = float(tgt.get("daily_budget") or per_adset_budget)
        if daily_budget < 1:
            daily_budget = per_adset_budget

        interests = [{"name": name} for name in (tgt.get("interests") or [])]
        if not interests:
            interests = [{"name": "Engineering"}, {"name": "Higher education"}]

        genders = tgt.get("genders") or [1, 2]
        if isinstance(genders, int):
            genders = [genders]

        funnel_stage = tgt.get("funnel_stage", "COLD")
        age_min = int(tgt.get("age_min", 17))
        age_max = int(tgt.get("age_max", 35))
        
        # ── Smart CTA Selection ──
        # Check if the document extraction suggested a global CTA
        extracted_cta = (scraped.get("cta") or "").upper().replace(" ", "_")
        if extracted_cta in _ALL_CTAS:
            cta = extracted_cta
        elif extracted_cta in _CTA_SYNONYMS:
            cta = _CTA_SYNONYMS[extracted_cta]
        else:
            # Fallback based on audience label and funnel stage
            label_upper = label.upper()
            if any(k in label_upper for k in ["CONTACT", "ENQUIRY", "CALL"]):
                cta = "CONTACT_US"
            elif any(k in label_upper for k in ["ADMISSION", "ENROLL", "JOIN", "SIGN"]):
                cta = "APPLY_NOW" if "COLLEGE" in label_upper or "COURSE" in label_upper else "SIGN_UP"
            else:
                cta = "LEARN_MORE" if funnel_stage == "COLD" else "SIGN_UP"

        per_bullet_budget = round(daily_budget / max(len(bullets), 1), 2)

        # ── One ad per bullet — each bullet is its own angle/hook ──
        ads_list = []
        for bi, bullet in enumerate(bullets):
            angle_num  = bi + 1
            hook       = bullet
            headline   = bullet[:40]
            # Use the next bullet as supporting copy if available, else repeat hook
            support    = bullets[bi + 1] if bi + 1 < len(bullets) else bullet
            primary    = f"{bullet} | {support}"[:125]

            ads_list.append({
                "ad_name":    f"Angle {angle_num} - {label}",
                "ad_type":    "VIDEO",
                "copy_angle": label,
                "hook":       hook,
                "ad_copy": {
                    "primary_text": primary,
                    "headline":     headline,
                    "description":  bullets[bi + 2][:30] if bi + 2 < len(bullets) else "",
                },
                "creative": {
                    "call_to_action":  cta,
                    "destination_url": "",
                    "image_hash":      "",
                },
                "image_prompt": (
                    f"Premium, high-end advertisement poster for {scraped.get('title', 'this brand')}. "
                    f"Theme: {label}. Key message: '{hook}'. "
                    f"Elegant typography, ample whitespace, high-class aesthetic, 16:9, 8k resolution."
                ),
                "pain_point":   label,
                "ad_reasoning": f"Bullet {angle_num} from the document for the '{label}' audience segment.",
            })

        ad_sets_out.append({
            "funnel_stage":         funnel_stage,
            "audience_type":        label,
            "adset_name":           f"{funnel_stage}_{label.replace(' ', '_')}_{age_min}-{age_max}_{location}",
            "strategy_label":       label,
            "daily_budget":         daily_budget,
            "total_overall_budget": round(daily_budget * suggested_duration, 2),
            "per_ad_budget":        per_bullet_budget,
            "adset_reasoning":      f"Pre-written ad set from document targeting '{label}' audience.",
            "targeting": {
                "age_min":   age_min,
                "age_max":   age_max,
                "genders":   genders,
                "locations": [{"country": location}],
                "interests": interests,
            },
            "ads": ads_list,
        })

    total_ads = sum(len(s["ads"]) for s in ad_sets_out)
    has_warm  = bool(warm_audiences.get("website_visitors", {}).get("available") or warm_audiences.get("engagement", {}).get("available"))
    has_hot   = bool(hot_audiences.get("add_to_cart", {}).get("available") or hot_audiences.get("checkout", {}).get("available"))

    # Pick the first ad set as the "best" for AI Insights display
    best_adset   = predefined_adsets[0] if predefined_adsets else {}
    best_label   = best_adset.get("label", "Document Audience")
    best_hook    = best_adset.get("bullets", [""])[0]
    product_name = scraped.get("title", "this product")

    return {
        "campaign_name":        campaign_name,
        "objective":            campaign_obj,
        "suggested_duration_days": suggested_duration,
        "suggested_daily_budget_units": round(total_budget_major / suggested_duration, 2),
        "special_ad_categories": [],
        "campaign_reasoning":   campaign_reasoning,
        "budget_summary": {
            "total_overall_budget":       total_budget_major,
            "suggested_duration_days":    suggested_duration,
            "planned_daily_budget_units": round(total_budget_major / suggested_duration, 2),
            "currency":                   currency_code,
            "symbol":                     budget_symbol,
        },
        # AI Strategic Insights fields — required by CampaignOverview.js
        "ai_recommendation": {
            "best_adset_index": 0,
            "best_audience":    best_label,
            "best_pain_point":  best_hook[:80] if best_hook else best_label,
            "best_cta":         "LEARN_MORE",
            "reason": (
                f"This audience segment is directly from the uploaded document. "
                f"All {len(predefined_adsets)} ad sets use the exact hooks and copy "
                f"written for {product_name}."
            ),
        },
        "product_analysis": {
            "product_type":           "service",
            "price_tier":             "mid_ticket",
            "niche":                  scraped.get("title", ""),
            "buying_intent":          "considered",
            "sales_cycle":            "short",
            "core_value_proposition": scraped.get("description", ""),
        },
        "ad_sets":           ad_sets_out,
        "currency":          currency_code,
        "funnel_available":  {"warm": has_warm, "hot": has_hot, "pixel_available": bool(pixel_id)},
        "product_intelligence": {
            "niche":                  scraped.get("title", ""),
            "core_value_proposition": scraped.get("description", ""),
        },
        "total_adsets": len(ad_sets_out),
        "total_ads":    total_ads,
        "source":       "predefined_document_adsets",
    }
    # ── Final Sanitization & CTA Mapping ──
    actual_daily_sum = _sanitize_ad_sets(result["ad_sets"], result["suggested_daily_budget_units"], scraped=scraped, currency_code=currency_code)
    result["suggested_daily_budget_units"] = actual_daily_sum
    
    # Update dependent budget fields after sanitization
    for ad_set in result["ad_sets"]:
        daily = float(ad_set.get("daily_budget", 0))
        ad_set["total_overall_budget"] = round(daily * suggested_duration, 2)
        n_ads = len(ad_set.get("ads", []))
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
    city:               Optional[str] = None,
    duration_days:      Optional[int] = None,
    adset_count:        Optional[int] = None,
    ads_per_set:        Optional[int] = None,
) -> Dict[str, Any]:
    """
    Generate campaign using pre-extracted document intelligence.
    Mimics the URL flow: first extract a rich 'scraped' object from the
    document text via LLM, then pass it through the same _generate_campaign
    pipeline as the URL → campaign flow.
    """
    # ── Step 1: Extract marketing-relevant structured data from the document ──
    # This mirrors what the URL scraper does for webpages.
    extract_prompt = f"""You are a marketing data extractor. Read the document below and extract structured marketing information.

DOCUMENT TEXT (first 6000 chars):
{raw_text[:6000]}

Return ONLY valid JSON (no markdown, no explanation):
{{
  "product_name": "<product or brand name — use 'N/A' if not found>",
  "tagline": "<main tagline or hero headline>",
  "description": "<2-3 sentence summary of what this product/service does>",
  "price": "<pricing info — e.g. '₹999/month' or 'N/A'>",
  "total_budget": "<budget amount if mentioned, e.g. 100000. Use a raw number if possible.>",
  "key_features": ["<feature 1>", "<feature 2>", "<feature 3>"],
  "target_audience": "<who this is for>",
  "pain_points_addressed": ["<pain 1>", "<pain 2>"],
  "cta": "<primary call to action — e.g. 'Sign Up', 'Contact Now', 'Learn More'>",
  "login_url": "<URL for sign-in or login if found in doc>",
  "contact_url": "<URL for contact page or WhatsApp if found in doc>",
  "product_type": "<ecommerce | saas | service | local | b2b | info_product>",
  "industry": "<industry or niche>",
  "key_stats": ["<stat 1: e.g. 92% Placement>", "<stat 2: e.g. 32 LPA Package>"],
  "ad_sets": [
    {{
      "index": 1,
      "label": "<Ad Set Label/Title from document>",
      "hooks": ["<hook 1 or bullet point 1>", "<hook 2 or bullet point 2>"],
      "targeting_hints": "<any age/location/interest hints mentioned for this specific set>"
    }}
  ]
}}

CRITICAL: Preserve original languages. If the document uses Tamil, Hindi, or any other language for hooks, taglines, or descriptions, you MUST keep them exactly as they are in the JSON output. Do NOT translate to English unless the document itself is in English."""

    llm = LLMService(deployment_name=os.getenv("AZURE_POWERFUL_MODEL_DEPLOYMENT"), temperature=1)
    # Use a neutral fallback title — will be overwritten by LLM extraction below.
    # IMPORTANT: do NOT use f"Document {doc_id}" here because the LLM copies
    # this title directly into the campaign_name field.
    scraped = {
        "title": raw_text[:60].strip().replace("\n", " ") or "Product",
        "description": raw_text[:300],
        "price": "N/A",
    }

    # ── Image detection: use vision LLM if raw_text is just the placeholder ──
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
  "cta": "<call to action text — e.g. 'Register Now', 'Call Us', 'Learn More'>",
  "login_url": "",
  "contact_url": "<phone/WhatsApp number if visible — e.g. '8310646758', else empty>",
  "product_type": "<ecommerce | saas | service | local | b2b | info_product>",
  "industry": "<industry or niche>",
  "key_stats": ["<any stats visible — e.g. 'FREE for 2 weeks', 'Limited Seats'>"],
  "ad_sets": []
}"""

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
        # If user provided a value in UI (passed as non-None), use it.
        # Otherwise, fall back to what we just extracted from the document.
        
        # Budget
        doc_budget_val = None
        doc_budget_raw = extracted.get("total_budget")
        if doc_budget_raw:
            try:
                clean_budget = re.sub(r"[^\d.]", "", str(doc_budget_raw))
                if clean_budget:
                    doc_budget_val = float(clean_budget)
            except:
                pass
        
        final_budget = total_budget if total_budget is not None else (doc_budget_val or 100.0)
        final_audience = audience if audience is not None else (extracted.get("target_audience") or "general audience")
        final_location = location if location is not None else (extracted.get("location") or "IN")
        final_objective = objective if objective is not None else extracted.get("objective")
        final_creative_pref = creative_preference if creative_preference is not None else "image ad"

        scraped = {
            "title": product_name,
            "description": " | ".join(filter(None, description_parts))[:600],
            "price": extracted.get("price", "N/A"),
            "key_stats": extracted.get("key_stats") or [],
            "cta": extracted.get("cta", ""),
            "login_url": extracted.get("login_url", ""),
            "contact_url": extracted.get("contact_url", ""),
        }

        # Build custom instructions from extraction
        if not custom_instructions:
            custom_instructions = (
                f"Product: {product_name}. "
                f"Industry: {extracted.get('industry', 'general')}. "
                f"Tagline: {extracted.get('tagline', '')}. "
                f"Target: {extracted.get('target_audience', '')}."
            )
        
        # Assign back for pass-through to _generate_campaign
        audience = final_audience
        total_budget = final_budget
        location = final_location
        objective = final_objective
        creative_preference = final_creative_pref

        # ── Extract ad sets from LLM JSON (replaces regex fallback) ──
        predefined_adsets = extracted.get("ad_sets", [])
        
        log.info(
            f"[DocCampaign] Extracted from doc {doc_id}: "
            f"product='{product_name}', type='{extracted.get('product_type')}', "
            f"price='{extracted.get('price')}', ad_sets={len(predefined_adsets)}"
        )
    except Exception as e:
        log.warning(f"[DocCampaign] Extraction LLM step failed ({e}), using raw text fallback")
        predefined_adsets = []  # ensure it's always defined
        # scraped title was already set to raw_text[:60] above — no "Document N" leak

    # ── Step 1b: Detect pre-written ad copy from the document ──
    # If no adsets found via LLM JSON, try the regex fallback (legacy)
    if not predefined_adsets:
        predefined_adsets = _extract_predefined_adsets(raw_text)
    
    if predefined_adsets:
        log.info(
            f"[DocCampaign] Using {len(predefined_adsets)} ad sets from document."
        )
        adset_directive_lines = []
        for ads in predefined_adsets:
            # Handle both JSON structure and regex structure
            label = ads.get("label") or ads.get("title", "Ad Set")
            idx = ads.get("index") or 0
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

        # Merge with any existing custom_instructions
        if custom_instructions:
            custom_instructions = f"{custom_instructions}\n\n{doc_copy_instruction}"
        else:
            custom_instructions = doc_copy_instruction
        
        # Force adset_count to match document if not explicitly set by user in UI
        if adset_count is None or adset_count == 0:
            adset_count = len(predefined_adsets)

    result = await _generate_campaign(
        product_url="", scraped=scraped,
        audience=audience, total_budget=total_budget,
        location=location, state=state, district=district, city=city,
        creative_preference=creative_preference, objective=objective,
        custom_instructions=custom_instructions, pixel_id=pixel_id,
        warm_audiences=warm_audiences or {}, hot_audiences=hot_audiences or {},
        currency_code=currency_code,
        duration_days=duration_days,
        intelligence=None,  # Force re-analysis with our richer scraped data
        adset_count=adset_count,
        ads_per_set=ads_per_set,
    )
    result["document_id"] = doc_id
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
    city:               Optional[str] = None,
    duration_days:      Optional[int] = None,
    adset_count:        Optional[int] = None,
    ads_per_set:        Optional[int] = None,
) -> Dict[str, Any]:
    """Generate a campaign from a natural-language business goal (no URL)."""
    scraped = {"title": business_goal[:80], "description": business_goal, "price": "N/A"}
    return await _generate_campaign(
        product_url="", scraped=scraped, audience=audience,
        total_budget=total_budget, 
        location=location, state=state, district=district, city=city,
        creative_preference=creative_preference, objective=objective,
        custom_instructions=custom_instructions, pixel_id=pixel_id,
        warm_audiences=warm_audiences or {}, hot_audiences=hot_audiences or {},
        currency_code=currency_code,
        duration_days=duration_days,
        adset_count=adset_count,
        ads_per_set=ads_per_set,
    )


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
            f"Recommended: {intel.get('recommended_adset_count')} ad sets × "
            f"{intel.get('recommended_ads_per_set')} ads"
        )
        return intel
    except Exception as e:
        log.warning(f"[GENERATOR] Product analysis failed ({e}), using defaults")
        return {
            "product_type": "service",
            "price_tier": "mid_ticket",
            "buying_intent": "research",
            "sales_cycle": "short",
            "niche": "general",
            "target_geography": "national",
            "competitors": [],
            "customer_pains": ["inefficiency", "wasted money", "poor results"],
            "customer_desires": ["more results", "save time", "grow revenue"],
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

    Strategy:
      1. Strip markdown code fences (```json ... ``` or ``` ... ```)
      2. Try to find the outermost { ... } block using a character scan
      3. Fall back to the stripped string so the caller can raise JSONDecodeError
    """
    # Step 1: strip markdown fences
    cleaned = re.sub(r"```(?:json)?", "", raw).strip().strip("`").strip()

    # Step 2: find the outermost { ... } block
    start = cleaned.find("{")
    if start != -1:
        depth = 0
        for i, ch in enumerate(cleaned[start:], start=start):
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return cleaned[start : i + 1]

    # Step 3: return cleaned string as-is, caller will handle JSONDecodeError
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
    city:               Optional[str] = None,
    duration_days:      Optional[int] = None,
    intelligence:       Optional[Dict[str, Any]] = None,
    adset_count:         Optional[int] = None,
    ads_per_set:         Optional[int] = None,
) -> Dict[str, Any]:
    warm_audiences = warm_audiences or {}
    hot_audiences  = hot_audiences or {}
    
    multiplier   = get_currency_multiplier(currency_code)
    # Use major units directly (e.g. Rupees/Dollars) instead of cents/paise
    total_budget_major = float(total_budget)

    has_warm = bool(
        warm_audiences.get("website_visitors", {}).get("available")
        or warm_audiences.get("engagement", {}).get("available")
    )
    has_hot = bool(
        hot_audiences.get("add_to_cart", {}).get("available")
        or hot_audiences.get("checkout", {}).get("available")
    )

    # Build location context string
    loc_parts = [f"Country: {location}"]
    if state: loc_parts.append(f"State/Region: {state}")
    if district: loc_parts.append(f"District: {district}")
    if city: loc_parts.append(f"City: {city}")
    location_context = ", ".join(loc_parts)

    # Step 1: understand the product (only if intelligence not provided)
    if not intelligence:
        intelligence = await _analyze_product(
            scraped, product_url, 
            custom_instructions=custom_instructions,
            location_context=location_context
        )

    # Build intelligence summary for Step 2 prompt
    product_intelligence = (
        f"Product: {scraped.get('title', '')}\n"
        f"Type: {intelligence.get('product_type', 'service')}\n"
        f"Niche: {intelligence.get('niche', 'general')}\n"
        f"Price Tier: {intelligence.get('price_tier', 'mid_ticket')} (Price: {scraped.get('price', 'N/A')})\n"
        f"Buying Intent: {intelligence.get('buying_intent', 'research')}\n"
        f"Sales Cycle: {intelligence.get('sales_cycle', 'short')}\n"
        f"Geography Focus: {intelligence.get('target_geography', 'national')}\n"
        f"Ideal Customer: {intelligence.get('ideal_customer_profile', 'N/A')}\n"
        f"Hard Proof / Stats: {', '.join(intelligence.get('key_stats_and_proof', []))}\n"
        f"Core Value: {intelligence.get('core_value_proposition', '')}\n"
        f"Customer Pains: {', '.join(intelligence.get('customer_pains', []))}\n"
        f"Customer Desires: {', '.join(intelligence.get('customer_desires', []))}\n"
        f"Differentiators: {', '.join(intelligence.get('unique_differentiators', []))}\n"
        f"Competitors: {', '.join(intelligence.get('competitors', []))}\n"
        f"Product URL: {product_url}\n"
        f"AI Reasoning: {intelligence.get('reasoning', '')}"
    )

    budget_symbol = get_currency_symbol(currency_code)

    log.info(
        f"[GENERATOR] Generating dynamic campaign for '{scraped.get('title', '')}' "
        f"| total_budget={budget_symbol}{total_budget} | currency={currency_code}"
    )
    
    # Set counts from user input or intelligence recommendation
    target_adsets = adset_count or intelligence.get("recommended_adset_count", 4)
    target_ads_per_set = ads_per_set or intelligence.get("recommended_ads_per_set", 3)

    if adset_count and ads_per_set:
        count_enforcement = f"CRITICAL REQUIREMENT: You MUST generate EXACTLY {target_adsets} ad sets and EXACTLY {target_ads_per_set} ads per set. Do not deviate under any circumstances."
    elif adset_count:
        count_enforcement = f"CRITICAL REQUIREMENT: You MUST generate EXACTLY {target_adsets} ad sets. Do not deviate under any circumstances. You can decide the number of ads per set (suggested: {target_ads_per_set})."
    elif ads_per_set:
        count_enforcement = f"CRITICAL REQUIREMENT: You MUST generate EXACTLY {target_ads_per_set} ads per set. You can decide the number of ad sets (suggested: {target_adsets})."
    else:
        count_enforcement = f"You should decide the number of ad sets based on the business. Suggested default is {target_adsets} ad sets."

    # Duration instruction
    if duration_days:
        duration_logic = f"CRITICAL: The user has requested a FIXED duration of {duration_days} days. You MUST use exactly this duration and split the budget acrossYOUR chosen ad sets based on this duration."
    else:
        duration_logic = "You must decide the best **suggested_duration_days** (e.g., 7, 10, 14, or 30 days) based on the business type and total budget."

    prompt = _CAMPAIGN_GEN_PROMPT.format(
        product_intelligence=product_intelligence,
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

    # Use the powerful model for campaign generation — the fast/nano model wraps
    # output in markdown and ignores 'Return ONLY valid JSON' instructions.
    llm          = LLMService(deployment_name=os.getenv("AZURE_POWERFUL_MODEL_DEPLOYMENT"), temperature=1.0)
    raw_response = await llm.predict(prompt, max_tokens=16384)
    cleaned      = _extract_json_from_response(raw_response)

    try:
        generated = json.loads(cleaned)
        ad_sets   = generated.get("ad_sets", [])

        # Inject real custom audience IDs where applicable
        _inject_custom_audiences(ad_sets, warm_audiences, hot_audiences)

        duration_days = float(generated.get("suggested_duration_days", 7))
        target_daily_sum = round(total_budget_major / duration_days, 2)

        # Enforce exact adset count and ads_per_set if requested
        if target_adsets and len(ad_sets) > target_adsets:
            ad_sets[:] = ad_sets[:target_adsets]
            log.info(f"[GENERATOR] Truncated ad sets to requested count: {target_adsets}")

        if target_ads_per_set:
            for s in ad_sets:
                if len(s.get("ads", [])) > target_ads_per_set:
                    s["ads"] = s["ads"][:target_ads_per_set]

        # Light post-process: enforce Meta constraints and normalize budget
        target_daily_sum = _sanitize_ad_sets(ad_sets, target_daily_sum, scraped=scraped, currency_code=currency_code)

        # Compute budget breakdown
        total_ads = sum(len(s.get("ads", [])) for s in ad_sets)
        total_adset_budget = sum(float(s.get("daily_budget", 0)) for s in ad_sets)

        # Ensure per_ad_budget is set on each ad set
        for ad_set in ad_sets:
            n_ads = len(ad_set.get("ads", []))
            if n_ads > 0:
                ad_set["per_ad_budget"] = round(float(ad_set.get("daily_budget", 0)) / n_ads, 2)

        # Ensure genders default to [1, 2] if missing
        for ad_set in ad_sets:
            targeting = ad_set.get("targeting", {})
            if "genders" not in targeting or not targeting["genders"]:
                targeting["genders"] = [1, 2]
            ad_set["targeting"] = targeting

        generated["budget_summary"] = {
            "total_overall_budget": total_budget_major,
            "suggested_duration_days": generated.get("suggested_duration_days", 7),
            "planned_daily_budget_units": target_daily_sum,
            "currency": currency_code,
            "symbol": budget_symbol,
        }
        
        # Ensure all ad sets have total_overall_budget properly calculated
        duration_days = float(generated["budget_summary"]["suggested_duration_days"])
        for ad_set in ad_sets:
            daily = float(ad_set.get("daily_budget", 0))
            ad_set["total_overall_budget"] = round(daily * duration_days, 2)
        generated["currency"] = currency_code

        # Metadata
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
        log.error(f"[GENERATOR] LLM returned non-JSON:\n{raw_response[:400]}")
        return _build_fallback(scraped, location, total_budget_major, intelligence, currency_code, budget_symbol)


# ---------------------------------------------------------------------------
# Inject real pixel-based audience IDs (non-destructive)
# ---------------------------------------------------------------------------

def _inject_custom_audiences(
    ad_sets: List[Dict[str, Any]],
    warm_audiences: Dict[str, Any],
    hot_audiences:  Dict[str, Any],
) -> None:
    """
    For WARM/HOT ad sets that the LLM created, inject real Meta audience IDs
    from the pixel-based audiences if available.
    """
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
            # Strip any fake numeric interest IDs the LLM may have invented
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
    currency_code: str = "USD"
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

    # Ensure we don't have more adsets than the budget can support
    if target_daily_sum < min_budget * n:
        max_allowed_adsets = max(1, int(target_daily_sum // min_budget))
        if n > max_allowed_adsets:
            ad_sets.sort(key=lambda x: float(x.get("daily_budget", 0)), reverse=True)
            ad_sets[:] = ad_sets[:max_allowed_adsets]
            n = len(ad_sets)
            log.warning(f"[GENERATOR] Reduced to {n} adsets to meet {min_budget} min budget.")
            
    # If the daily sum is absolutely less than the minimum for the remaining adsets, bump it
    if target_daily_sum < min_budget * n:
        target_daily_sum = min_budget * n

    for i, ad_set in enumerate(ad_sets):
        # Budget floor
        try:
            val = float(ad_set.get("daily_budget", 0))
        except (ValueError, TypeError):
            val = 0

        if val < min_budget:
            ad_set["daily_budget"] = min_budget
            log.warning(f"[GENERATOR] Ad set {i+1} had bad budget — reset to {min_budget}")

    # Final Step: Normalize all budgets to ensure they sum exactly to target_daily_sum
    current_sum = sum(float(s.get("daily_budget", 0)) for s in ad_sets)
    if current_sum > 0:
        ratio = target_daily_sum / current_sum
        for s in ad_sets:
            s["daily_budget"] = round(float(s.get("daily_budget", 0)) * ratio, 2)
            # Re-enforce min budget after scaling
            if s["daily_budget"] < min_budget:
                s["daily_budget"] = min_budget
    else:
        even = round(target_daily_sum / max(n, 1), 2)
        for s in ad_sets:
            s["daily_budget"] = max(min_budget, even)

    # Correct for rounding errors
    new_sum = sum(float(s["daily_budget"]) for s in ad_sets)
    diff = round(target_daily_sum - new_sum, 2)
    if diff != 0 and ad_sets:
        largest_set = max(ad_sets, key=lambda x: float(x.get("daily_budget", 0)))
        new_val = round(float(largest_set["daily_budget"]) + diff, 2)
        if new_val >= min_budget:
            largest_set["daily_budget"] = new_val

    for i, ad_set in enumerate(ad_sets):
        # Name fallback
        if not ad_set.get("adset_name"):
            stage = ad_set.get("funnel_stage", "COLD")
            aud   = ad_set.get("audience_type", f"Audience {i+1}")
            ad_set["adset_name"] = f"{stage} — {aud}"

        # Validate CTA in each ad
        for ad in ad_set.get("ads", []):
            creative = ad.get("creative", {})
            raw_cta = (creative.get("call_to_action") or "").upper().strip().replace(" ", "_")
            
            if raw_cta in _ALL_CTAS:
                final_cta = raw_cta
            elif raw_cta in _CTA_SYNONYMS:
                final_cta = _CTA_SYNONYMS[raw_cta]
            else:
                # Assign a safe default based on funnel stage
                stage = ad_set.get("funnel_stage", "COLD")
                final_cta = {
                    "COLD": "LEARN_MORE",
                    "WARM": "GET_QUOTE",
                    "HOT":  "SEND_MESSAGE",
                }.get(stage, "LEARN_MORE")
            
            creative["call_to_action"] = final_cta

            # ── Smart Destination URL Override ──
            # If we have specific URLs from document extraction, use them
            if scraped:
                if final_cta == "SIGN_UP" and scraped.get("login_url"):
                    creative["destination_url"] = scraped["login_url"]
                    log.info(f"[GENERATOR] Overriding SIGN_UP destination with login_url: {scraped['login_url']}")
                elif final_cta == "CONTACT_US" and scraped.get("contact_url"):
                    creative["destination_url"] = scraped["contact_url"]
                    log.info(f"[GENERATOR] Overriding CONTACT_US destination with contact_url: {scraped['contact_url']}")


# ---------------------------------------------------------------------------
# Fallback (when LLM fails to return valid JSON)
# ---------------------------------------------------------------------------

def _build_fallback(
    scraped:      Dict[str, str],
    location:     str,
    budget_major: float,
    intelligence: Dict[str, Any],
    currency_code: str = "USD",
    currency_symbol: str = "$",
) -> Dict[str, Any]:
    """
    Minimal dynamic fallback — uses intelligence recommendations.
    """
    n_sets  = intelligence.get("recommended_adset_count", 3)
    n_ads   = intelligence.get("recommended_ads_per_set", 3)
    suggested_duration_days = 7
    daily_budget_total = budget_major / suggested_duration_days
    budget_each = max(1.0, daily_budget_total / n_sets)

    angles = [
        ("Primary Pain",    "LEARN_MORE"),
        ("Cost Problem",    "LEARN_MORE"),
        ("Time Problem",    "SIGN_UP"),
        ("Mistake Aware",   "GET_QUOTE"),
        ("Desire / Outcome","CONTACT_US"),
        ("Social Proof",    "SIGN_UP"),
        ("Comparison",      "LEARN_MORE"),
    ]

    audiences = [
        ("Problem Aware", "COLD"),
        ("Interest-Based","COLD"),
        ("Aspirational",  "WARM"),
        ("Pain Trigger",  "WARM"),
        ("Premium",       "HOT"),
    ][:n_sets]

    ad_sets = []
    for aud_label, stage in audiences:
        ads = []
        for angle_label, cta in angles[:n_ads]:
            # Build a simple angle-specific image prompt for the fallback case
            _angle_scene = {
                "Primary Pain":    "frustrated person staring at a problem they cannot solve",
                "Cost Problem":    "split screen: money draining away on left, money saved on right",
                "Time Problem":    "clock spinning fast, person looking stressed surrounded by tasks",
                "Mistake Aware":   "person realizing they made a common mistake, looking shocked",
                "Desire / Outcome":"happy confident person celebrating a successful outcome",
                "Social Proof":    "collage of happy customers with thumbs up expressions",
                "Comparison":      "side-by-side comparison: old way messy on left, new way clean on right",
            }
            scene = _angle_scene.get(angle_label, "professional scene related to the product")
            image_prompt_dict = {
                "visual_dna": {
                    "subject_description": f"Focus on {scene}",
                    "wardrobe": "Professional appropriate attire",
                    "action_or_expression": "Confident and engaged"
                },
                "environment": {
                    "setting": f"A professional setting related to {scraped.get('title', 'this product')}",
                    "lighting_atmosphere": "Bright and confident mood",
                    "color_palette": "Blue and white color palette"
                },
                "composition": {
                    "framing": "Wide shot",
                    "aesthetic_style": "Premium high-end graphic advertisement poster",
                    "layout_rules": "Clean minimal background, ample negative space, highly professional graphic design look, not clumsy"
                },
                "text_overlay": {
                    "primary_text": f"{scraped.get('title', 'Product')}",
                    "typography_style": "Elegant typography"
                },
                "technical_specs": {
                    "aspect_ratio": "16:9",
                    "resolution": "8k"
                },
                "detailed_summary": f"This image will feature a {scene} related to the product."
            }
            ads.append({
                "ad_name": angle_label,
                "ad_type": "IMAGE",
                "copy_angle": angle_label,
                "hook": f"Here's what most people don't know about {scraped.get('title', 'this')}...",
                "ad_copy": {
                    "primary_text": scraped.get("description", "")[:125],
                    "headline": scraped.get("title", "")[:40],
                    "description": "Learn more today",
                },
                "creative": {"call_to_action": cta, "destination_url": "", "image_hash": ""},
                "image_prompt": image_prompt_dict,
                "pain_point": angle_label,
                "ad_reasoning": f"This '{angle_label}' angle is proven to disrupt scrolling and generate reach by directly addressing a key audience driver.",
            })

        ad_sets.append({
            "funnel_stage":   stage,
            "audience_type":  aud_label,
            "adset_name":     f"{stage} — {aud_label}",
            "strategy_label": aud_label,
            "daily_budget":   budget_each,
            "per_ad_budget": budget_each // max(len(ads), 1),
            "adset_reasoning": f"Targeting the '{aud_label}' segment ensures high relevance for the {stage} stage, maximizing budget efficiency and engagement.",
            "targeting": {
                "age_min": 18, "age_max": 65,
                "genders": [1, 2],
                "locations": [{"country": location}],
                "interests": [],
            },
            "ads": ads,
        })

    total_ads_count = sum(len(s["ads"]) for s in ad_sets)
    total_adset_budget = sum(s["daily_budget"] for s in ad_sets)

    return {
        "campaign_name":        f"{scraped.get('title', 'New')} Campaign",
        "objective":            intelligence.get("recommended_objective", "OUTCOME_LEADS"),
        "special_ad_categories": [],
        "product_analysis":     intelligence,
        "budget_summary": {
            "overall_total_budget_units": budget_major,
            "overall_total_budget_value": budget_major,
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
        "campaign_reasoning": f"This multi-stage structure is designed to first build broad reach among target users, then systematically drive high-intent engagement. (Fallback Generation)",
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
# NEW: Asset-Based Campaign Generation (does NOT touch existing functions)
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
   - Set remove_bg to true ONLY if the instructions clearly imply cutting out subjects (e.g. politician headshot to place on different backgrounds, product on white).
   - Set remove_bg to false if images are meant to be used whole (e.g. existing posters, banners, event photos).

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
) -> Dict[str, Any]:
    """
    NEW: Entry-point for asset-based campaign generation.

    Accepts any combination of: URL + uploaded images + custom instructions.
    The AI decides how to use each input based on the instructions.
    Feeds result into the same existing _generate_campaign function.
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
                "A vibrant outdoor public space with soft bokeh lighting, no people, no text."
            ],
            "recommended_objective": "OUTCOME_LEADS",
            "suggested_headline": "Join Us Today",
            "suggested_sub_text": custom_instructions[:60],
        }

    # If URL was provided, also scrape it to enrich the product context
    scraped_from_url: Dict[str, str] = {}
    if product_url:
        try:
            scraped_from_url = await scrape_product_url(product_url)
            log.info(f"[ASSET GENERATOR] Scraped URL: {scraped_from_url.get('title', 'No title')}")
        except Exception as e:
            log.warning(f"[ASSET GENERATOR] URL scraping failed: {e}")

    # Build synthetic scraped dict — merge URL data + AI-inferred context
    inferred_context = asset_context.get("inferred_context", custom_instructions[:100])
    url_desc = scraped_from_url.get("description", "")
    scraped = {
        "title":       scraped_from_url.get("title") or asset_context.get("inferred_business_type", "Campaign"),
        "description": " | ".join(filter(None, [url_desc[:300], inferred_context, ", ".join(asset_context.get("key_messages", []))])),
        "price":       scraped_from_url.get("price", "N/A"),
    }

    # Feed into the exact same campaign generation pipeline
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
    )

    # Attach asset-specific metadata for the compositing pipeline
    campaign["asset_compositing"] = {
        "has_images":          num_images > 0,
        "remove_bg":           asset_context.get("remove_bg", False),   # AI decided
        "image_usage_intent":  asset_context.get("image_usage_intent",  "as-is"),
        "suggested_headline":  asset_context.get("suggested_headline",  ""),
        "suggested_sub_text":  asset_context.get("suggested_sub_text",  ""),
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
  "visual_dna": {{
    "subject_description": "<Describe the person or main subject>",
    "wardrobe": "<Specific clothing>",
    "action_or_expression": "<What they are doing or feeling>"
  }},
  "environment": {{
    "setting": "<Describe the background/scene>",
    "lighting_atmosphere": "<e.g., bright, moody, cinematic>",
    "color_palette": "<Colors that match the brand/niche>"
  }},
  "composition": {{
    "framing": "<e.g., wide shot, close up, eye-level>",
    "aesthetic_style": "<e.g., premium high-end advertisement poster, minimalist, corporate>",
    "layout_rules": "<e.g., ample negative space, rule of thirds, not clumsy>"
  }},
  "text_overlay": {{
    "primary_text": "<Exact text strings to be rendered natively. Respect language (Tamil, etc.) if specified in custom instructions.>",
    "typography_style": "<e.g., elegant sans-serif, bold clear font>"
  }},
  "technical_specs": {{
    "aspect_ratio": "16:9",
    "resolution": "8k"
  }},
  "detailed_summary": "<A highly descriptive, human-readable summary of how the image will look, feel, and the story it will tell.>"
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
    for attempt in range(1, max_retries + 1):
        raw = await llm.predict(prompt, max_tokens=4096)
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
