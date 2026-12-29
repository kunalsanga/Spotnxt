import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import asyncio
import time
from db.session import AsyncSessionLocal
from sqlalchemy import text

async def test_db():
    print("Testing AsyncSessionLocal connection to Supabase DB...")
    start = time.time()
    try:
        async with AsyncSessionLocal() as session:
            res = await session.execute(text("SELECT 1;"))
            row = res.scalar()
            print(f"SUCCESS: DB CONNECTED in {time.time() - start:.2f}s! Query result: {row}")
    except Exception as e:
        print(f"FAILED: DB CONNECTION in {time.time() - start:.2f}s: {e}")

if __name__ == "__main__":
    asyncio.run(test_db())
