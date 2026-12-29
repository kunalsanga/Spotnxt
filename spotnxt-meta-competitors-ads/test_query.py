import asyncio
import json
from db import AsyncSessionLocal
from services.intelligence_service import IntelligenceService

async def test():
    async with AsyncSessionLocal() as db:
        res1 = await IntelligenceService.get_brand_intelligence(db, 'increed')
        res2 = await IntelligenceService.get_brand_intelligence(db, 'moneyview')
        res3 = await IntelligenceService.get_brand_intelligence(db, 'fibe')
        
        print("increed active ads:", res1.get('active_ads'))
        print("moneyview active ads:", res2.get('active_ads'))
        print("fibe active ads:", res3.get('active_ads'))

if __name__ == "__main__":
    import sys
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(test())
