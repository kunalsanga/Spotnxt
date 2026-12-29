import asyncio
import json
from db import AsyncSessionLocal
from services.intelligence_service import IntelligenceService
from models import CompetitorAdStaging
from sqlalchemy import select, or_
from brand_config import get_brand_db_keys

async def test():
    async with AsyncSessionLocal() as db:
        top1 = await IntelligenceService.get_top_ads(db, 'increed', limit=2)
        print("increed top ads:", len(top1))
        
        # Test brand_ads logic directly
        brand = 'moneyview'
        db_keys = get_brand_db_keys(brand)
        key_conds = [CompetitorAdStaging.competitor_id.ilike(k) for k in db_keys]
        stmt = select(CompetitorAdStaging).where(
            or_(*key_conds),
            CompetitorAdStaging.is_active == True,
        ).limit(2)
        res = await db.execute(stmt)
        ads = res.scalars().all()
        print("moneyview ads endpoint logic:", len(ads))

if __name__ == "__main__":
    import sys
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(test())
