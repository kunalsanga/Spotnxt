# agents/tools/analysis/competitor_analysis/__init__.py
import logging
from .api_client import MetaAdsLibraryClient
from .pinchtab_client import PinchtabClient
from .fingerprint_engine import AdFingerprintEngine
from .storage import CompetitorStorage
from .comparison_agent import CompetitorOptimizer

logger = logging.getLogger(__name__)

async def run_competitor_analysis(search_term: str, current_ad_concept: str):
    """
    Main pipeline function.
    1. Fetch real competitor ads (Try Pinchtab first, fallback to Meta API)
    2. Turn them into fingerprints
    3. Save them
    4. Retrieve the best matches
    5. Compare and Recommend
    """
    pinchtab_client = PinchtabClient()
    api_client = MetaAdsLibraryClient()
    fingerprinter = AdFingerprintEngine()
    storage = CompetitorStorage()
    optimizer = CompetitorOptimizer()

    # Step 1: Fetch & Store (This builds your intelligence over time)
    # STRATEGY: Try Pinchtab Scraping first. If it fails or returns empty, fallback to API.
    logger.info(f"🔍 Competitor Engine: Attempting to scrape ads for '{search_term}' via Pinchtab...")
    raw_ads = pinchtab_client.fetch_competitor_ads(search_term, target_count=20)
    
    if not raw_ads:
        logger.warning(f"⚠️ Pinchtab scrape failed or empty for '{search_term}'. Falling back to Meta Graph API...")
        raw_ads = api_client.fetch_competitor_ads(search_term, limit=10)
        
    if not raw_ads:
        logger.warning("⚠️ Both Pinchtab and Meta API failed to find ads. Comparison will be limited.")
    else:
        logger.info(f"✅ Found {len(raw_ads)} total competitor ads for fingerprinting.")

    # Process fetched ads (Fire and forget or wait)
    # We cap the processing to the top 10 winners to avoid massive LLM bills/delays during one run
    top_winners = raw_ads[:10]
    for ad in top_winners:
        fp = await fingerprinter.generate_fingerprint(ad)
        await storage.save_fingerprint(ad, fp)

    # Step 2: Analyze current concept
    # First, fingerprint the user's current concept so we know what to compare
    user_fp = await fingerprinter.generate_fingerprint({'ad_creative_bodies': [current_ad_concept]})
    
    # Step 3: Retrieve relevant context
    competitor_context = await storage.get_winning_patterns(
        industry=user_fp.get('industry', 'SaaS'),
        objective=user_fp.get('objective', 'Sales')
    )

    # Step 4: Run Optimization
    return await optimizer.analyze(user_fp, competitor_context)