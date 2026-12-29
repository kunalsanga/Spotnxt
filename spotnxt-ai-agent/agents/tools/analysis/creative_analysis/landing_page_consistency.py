import logging
import json
import os
from typing import Dict, Any, List
from langchain_core.messages import SystemMessage, HumanMessage
from langchain_openai import AzureChatOpenAI, ChatOpenAI
from agents.state import AgentState
from agents.tools.analysis.webscrapping.landing_page_scraper import LandingPageScraper
from dotenv import load_dotenv

# Load env vars
load_dotenv()

logger = logging.getLogger(__name__)

# Initialize LLM (Shared Pattern)
try:
    api_key = os.getenv("AZURE_OPENAI_KEY_POWERFUL") or os.getenv("AZURE_OPENAI_KEY")
    azure_endpoint = os.getenv("AZURE_OPENAI_ENDPOINT_POWERFUL") or os.getenv("AZURE_OPENAI_ENDPOINT")
    api_version = os.getenv("AZURE_API_VERSION_POWERFUL") or os.getenv("AZURE_API_VERSION")
    deployment = os.getenv("AZURE_POWERFUL_MODEL_DEPLOYMENT")

    if azure_endpoint and "openai/v1" in azure_endpoint:
        llm = ChatOpenAI(
            model=deployment,
            api_key=api_key,
            base_url=azure_endpoint,
            temperature=1.0
        )
    else:
        llm = AzureChatOpenAI(
            azure_deployment=deployment,
            openai_api_version=api_version,
            azure_endpoint=azure_endpoint,
            api_key=api_key,
            temperature=1.0 # Fixed: Model requires default temperature of 1.0
        )
except Exception as e:
    logger.warning(f"⚠️ [LP CONSISTENCY] Failed to init LLM: {e}")
    llm = None

async def _invoke_llm(creative_context: str, page_content: str, url: str) -> Dict[str, Any]:
    """Helper to invoke the LLM for consistency check."""
    if not llm:
        return {"error": "LLM not initialized"}
        
    prompt = f"""
    You are a strict Ad Consistency Validator. 
    Compare the AD CREATIVE with the LANDING PAGE CONTENT.
    
    GOAL: Ensure the user experience is seamless. 
    - Identify KEY PROMISES or CLAIMS in the ad (e.g., price, specific service, unique selling point).
    - Verify if these specific promises are visible on the landing page.
    - If the ad is generic (brand awareness), check if the landing page is relevant to the brand.
    - If images/style are completely different, flag it.

    AD CREATIVE:
    {creative_context}

    LANDING PAGE CONTENT:
    {page_content[:4000]}... (truncated)

    OUTPUT EXAMPLE (JSON ONLY):
    {{
        "is_consistent": true/false,
        "score": 0-100,
        "issue": "Brief description of the mismatch (or 'None')",
        "recommendation": "What to fix on the LP or Ad",
        "evidence": "Compare specific claims. e.g. 'Ad promised [X], but Landing Page only mentioned [Y].' or 'Ad claim [Z] confirmed on page.'"
    }}
    
    Return ONLY valid JSON.
    """

    try:
        response = await llm.ainvoke([
            SystemMessage(content="You are a helpful AI assistant that outputs JSON."),
            HumanMessage(content=prompt)
        ])
        
        content = response.content.strip()
        if "```" in content:
            content = content.replace("```json", "").replace("```", "").strip()
        
        analysis = json.loads(content)
        return analysis

    except Exception as e:
        logger.error(f"❌ [LP CONSISTENCY] LLM Error: {e}")
        return {"status": "error", "error": str(e)}

async def landing_page_consistency_node(state: AgentState) -> AgentState:
    """
    Analyzes consistency between Ad Creative and Landing Page.
    Only runs if a valid 'website_url' exists in the creative.
    """
    logger.info("--- 🔗 [LOG] Starting Landing Page Consistency Check ---")
    
    new_state = dict(state)
    creatives = new_state.get("creatives", [])
    
    if not llm:
        logger.warning("⚠️ [LP CONSISTENCY] LLM not available. Skipping.")
        return new_state

    scraper = LandingPageScraper(timeout=15)
    
    # Cache for this run to avoid redundant scrapes/LLM calls
    scrape_cache = {}
    analysis_cache = {}
    
    for creative in creatives:
        # 1. Check for URL
        url = creative.get("website_url")
        if not url:
            continue
            
        logger.info(f"🔍 [LP CONSISTENCY] Processing Ad '{creative.get('ad_name')}': {url}")
        
        # 2. Get Scrape Content (from cache or live)
        if url in scrape_cache:
            scrape_result = scrape_cache[url]
            logger.info(f"   - Reusing cached scrape for {url}")
        else:
            scrape_result = await scraper.scrape_url(url)
            scrape_cache[url] = scrape_result
        
        if scrape_result.get("status") != "success":
            logger.warning(f"⚠️ [LP CONSISTENCY] Scrape failed for {url}: {scrape_result.get('error')}")
            creative["landing_page_audit"] = {
                "status": "error",
                "error": f"Could not access landing page: {scrape_result.get('error')}"
            }
            continue

        page_content = scrape_result.get("content", "")
        
        # 3. Prepare Creative Context
        visual_data = creative.get("visual_analysis") or {}
        ad_text = (creative.get("body") or creative.get("primary_text") or "").strip()
        headline = (creative.get("headline") or creative.get("title") or "").strip()
        
        # Defensive Check: If we truly have no text, LLM will fail or give poor results
        if not ad_text and not headline and "ocr_text" not in visual_data:
             logger.warning(f"⚠️ [LP CONSISTENCY] No text content for creative {creative.get('ad_id')}. Skipping LLM.")
             creative["landing_page_audit"] = {
                 "status": "skipped",
                 "error": "Ad creative has no caption or headline to verify."
             }
             continue

        creative_context = f"Headline: {headline}\nAd Body: {ad_text}\nOCR Text: {visual_data.get('ocr_text', 'N/A')}\nClaims: {visual_data.get('claims', 'N/A')}"
        
        # 4. LLM Analysis (from cache or live)
        # We cache based on (URL + Ad Context) to handle same URL with different ads
        cache_key = f"{url}|{creative_context}"
        if cache_key in analysis_cache:
            logger.info(f"   - Reusing cached LLM analysis for {creative.get('ad_name')}")
            creative["landing_page_audit"] = analysis_cache[cache_key]
            continue
            
        # Perform Live Analysis
        analysis = await _invoke_llm(creative_context, page_content, url)
        creative["landing_page_audit"] = analysis
        analysis_cache[cache_key] = analysis
        logger.info(f"✅ [LP CONSISTENCY] Analysis complete for {url}. Result: {analysis.get('is_consistent')}")

    # Update state
    new_state["creatives"] = creatives
    return new_state
