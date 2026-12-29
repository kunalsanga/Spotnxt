import asyncio
from db import AsyncSessionLocal
from services.intelligence_service import IntelligenceService
from models import BrandIntelligence
from sqlalchemy import select

async def fix_and_verify():
    brand = 'Kalyan Jewellers'
    async with AsyncSessionLocal() as db:
        print(f"--- 1. Refreshing brand summary for {brand} ---")
        summary = await IntelligenceService.refresh_brand_summary(db, brand)
        await db.commit()
        print("Refresh complete and committed.")
        
        print("\n--- 2. Verifying brand_intelligence table ---")
        stmt = select(BrandIntelligence).where(BrandIntelligence.brand.ilike(brand))
        res = await db.execute(stmt)
        row = res.scalar_one_or_none()
        
        if row:
            print(f"Found row in brand_intelligence: {row.brand}")
            print(f"Total collected ads: {row.total_collected_ads}")
            print(f"Active ads: {row.active_ads}")
        else:
            print("Row NOT found!")

        print("\n--- 3. Verifying /intelligence-summary endpoint equivalent ---")
        api_summary = await IntelligenceService.get_brand_summary(db, brand)
        if api_summary:
            print(f"Summary Endpoint -> Total: {api_summary.get('total_collected_ads')}, Active: {api_summary.get('active_ads')}")
        else:
            print("Summary Endpoint -> returned None (404)")

        print("\n--- 4. Verifying /intelligence endpoint equivalent ---")
        api_intel = await IntelligenceService.get_brand_intelligence(db, brand)
        print(f"Intelligence Endpoint -> Active: {api_intel.get('active_ads')}")

if __name__ == "__main__":
    import sys
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(fix_and_verify())
