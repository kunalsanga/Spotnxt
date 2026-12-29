# scripts/init_competitor_db.py
import asyncio
import sys
import os

# Add the project root to sys.path so imports work
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from db.competitor_session import competitor_engine, CompetitorBase
# Import model to register it with Base
from models.competitor_intelligence import CompetitorAd 

async def init_db():
    print("🚀 Initializing Competitor Intelligence Database...")
    try:
        async with competitor_engine.begin() as conn:
            # This creates the table if it doesn't exist
            await conn.run_sync(CompetitorBase.metadata.create_all)
        print("✅ Competitor Tables created successfully.")
    except Exception as e:
        print(f"❌ Error initializing Competitor DB: {e}")

if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(init_db())