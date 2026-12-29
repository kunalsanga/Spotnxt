import asyncio
from db import AsyncSessionLocal
from sqlalchemy import select, text
from models import CompetitorAdStaging, BrandIntelligence, BrandResolution
from services.intelligence_service import IntelligenceService
from brand_config import get_brand_db_keys

async def investigate():
    brand = 'Kalyan Jewellers'
    async with AsyncSessionLocal() as db:
        print("--- 1, 2, 3: DB Query for CompetitorAdStaging ---")
        stmt = select(CompetitorAdStaging).where(CompetitorAdStaging.competitor_id.ilike(brand))
        res = await db.execute(stmt)
        ads = res.scalars().all()
        
        print(f"Total ads in staging for {brand}: {len(ads)}")
        for ad in ads:
            print(f"Ad ID: {ad.ad_id} | is_active: {ad.is_active} | end_date: {ad.end_date} | page_name: {ad.page_name}")
            
        print("\n--- 4: DB Query for BrandIntelligence and BrandResolution ---")
        stmt_intel = select(BrandIntelligence).where(BrandIntelligence.brand.ilike(brand))
        res_intel = await db.execute(stmt_intel)
        intel_row = res_intel.scalar_one_or_none()
        if intel_row:
            print(f"BrandIntelligence -> active_ads: {intel_row.active_ads}, inactive_ads: {intel_row.inactive_ads}, total_collected_ads: {intel_row.total_collected_ads}")
        else:
            print("No BrandIntelligence row found.")
            
        stmt_res = select(BrandResolution).where(BrandResolution.requested_brand.ilike(brand))
        res_res = await db.execute(stmt_res)
        res_row = res_res.scalar_one_or_none()
        if res_row:
            print(f"BrandResolution -> requested_brand: {res_row.requested_brand}, resolved_page_name: {res_row.resolved_page_name}, resolved_page_id: {res_row.resolved_page_id}")
        else:
            print("No BrandResolution row found.")
            
        print("\n--- 5, 6, 7, 8: API Endpoint Test ---")
        print("Testing IntelligenceService.get_brand_intelligence (API endpoint equivalent)")
        api_res = await IntelligenceService.get_brand_intelligence(db, brand)
        print(f"API -> active_ads: {api_res.get('active_ads')}")
        
        print("\nTesting IntelligenceService.get_brand_summary (Summary endpoint equivalent)")
        summary_res = await IntelligenceService.get_brand_summary(db, brand)
        if summary_res:
            print(f"API Summary -> active_ads: {summary_res.get('active_ads')}, inactive: {summary_res.get('inactive_ads')}, total: {summary_res.get('total_collected_ads')}")
        else:
            print("API Summary -> None")

if __name__ == "__main__":
    import sys
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(investigate())
