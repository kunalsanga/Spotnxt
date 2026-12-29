import asyncio
import sys
import os
import logging

sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from agents.tools.analysis.competitor_analysis.api_client import MetaAdsLibraryClient
from agents.tools.analysis.competitor_analysis.fingerprint_engine import AdFingerprintEngine
from agents.tools.analysis.competitor_analysis.storage import CompetitorStorage
from config import settings

# Setup Logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("CompetitorSeeding")

# --- FATAKPAY INTELLIGENCE TARGETS (MAPPED TO PAGE IDs) ---
# Using Page IDs is 100% more reliable than keyword search
COMPETITORS = {
    # Direct Salary Advance
    "Fibe": "103348396677949",           # Verified ID
    "mPokket": "1668678393392419",       # Verified ID
    "Refyne": "101377821946864",         # Verified ID
    
    # BNPL & Cards
    "Uni Cards": "100762692233634",      # Verified ID
    "Slice": "569646466548766",          # Verified ID
    "LazyPay": "1646394502353386",       # Verified ID
    "Simpl": "1856336317926947",         # Verified ID
    
    # Aggressive Fintechs
    "KreditBee": "143646506046347",      # Verified ID
    "Navi": "106733227763785",           # Verified ID
    "MoneyView": "735301326553257"       # Verified ID
}

async def seed_intelligence_layer():
    print(f"🚀 Starting Intelligence Seeding for Client: FATAKPAY")
    print(f"🎯 Targets: {len(COMPETITORS)} Competitors (Using Stable Page IDs)")
    print(f"💾 Database: {settings.COMPETITOR_DB_URL}")
    print("-" * 50)

    client = MetaAdsLibraryClient()
    fingerprinter = AdFingerprintEngine()
    storage = CompetitorStorage()

    total_ads_found = 0
    total_ads_saved = 0

    for name, page_id in COMPETITORS.items():
        print(f"\n🔍 Scanning competitor: {name} (ID: {page_id})...")
        
        # USE PAGE ID SEARCH (is_page_id=True)
        winning_ads = client.fetch_winning_ads(search_term_or_id=page_id, is_page_id=True, limit=15)
        
        if not winning_ads:
            print(f"   ⚠️ No winning ads found for {name} (Active < {settings.MIN_DAYS_ACTIVE} days).")
            continue

        print(f"   ✅ Found {len(winning_ads)} proven ads. Extracting intelligence...")

        for ad in winning_ads:
            try:
                # Intelligent Fingerprinting
                fingerprint = await fingerprinter.generate_fingerprint(ad)
                
                # Tag Industry
                if name in ["Fibe", "Refyne", "mPokket"]:
                    fingerprint["industry"] = "Salary Advance"
                elif name in ["Uni Cards", "Slice", "LazyPay", "Simpl"]:
                    fingerprint["industry"] = "BNPL"
                else:
                    fingerprint["industry"] = "Personal Loan"

                # Store
                await storage.save_fingerprint(ad, fingerprint)
                
                total_ads_saved += 1
                hook = fingerprint.get('hook_type', 'Unknown')
                print(f"      [Saved] Hook: {hook[:40]}...")
                
            except Exception as e:
                logger.error(f"      ❌ Error processing ad {ad.get('id')}: {e}")

        total_ads_found += len(winning_ads)

    print("-" * 50)
    print(f"🎉 Seeding Complete!")
    print(f"📊 Total Winners Found: {total_ads_found}")
    print(f"💾 Total Patterns Stored: {total_ads_saved}")

if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(seed_intelligence_layer())