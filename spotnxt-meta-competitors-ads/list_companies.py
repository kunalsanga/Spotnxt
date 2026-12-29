import asyncio
from db import AsyncSessionLocal
from sqlalchemy import select
from models import BrandIntelligence

async def print_companies():
    async with AsyncSessionLocal() as db:
        # brand_intelligence contains exactly the rolled up, deduplicated, canonical companies from staging
        stmt = select(BrandIntelligence).order_by(BrandIntelligence.brand.asc())
        res = await db.execute(stmt)
        rows = res.scalars().all()
        
        print(f"Total companies: {len(rows)}\n")
        for i, row in enumerate(rows, 1):
            print(f"{i}. {row.brand} — {row.active_ads} active ads")

if __name__ == "__main__":
    import sys
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(print_companies())
