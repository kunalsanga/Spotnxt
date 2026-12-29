import asyncio
from db import AsyncSessionLocal
from services.intelligence_service import IntelligenceService

async def verify():
    async with AsyncSessionLocal() as db:
        # Full list
        full_summaries = await IntelligenceService.get_all_brand_summaries(db, niche=None, active_only=False)
        # Active only
        active_summaries = await IntelligenceService.get_all_brand_summaries(db, niche=None, active_only=True)
        
        full_count = len(full_summaries)
        active_count = len(active_summaries)
        
        print(f"Full company count: {full_count}")
        print(f"Active company count: {active_count}")
        
        active_brands = [s['brand'] for s in active_summaries]
        
        # Verify specific 5 companies are not in active list
        target_zero_brands = ["CASHe", "Lendingkart", "LoanTap", "Navi", "playschools"]
        
        missing = []
        for b in target_zero_brands:
            if b in active_brands:
                missing.append(b)
                
        if not missing:
            print("Verified: CASHe, Lendingkart, LoanTap, Navi, and playschools DO NOT appear in the active list.")
        else:
            print(f"FAILED: The following companies unexpectedly appeared in active list: {missing}")

if __name__ == "__main__":
    import sys
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(verify())
