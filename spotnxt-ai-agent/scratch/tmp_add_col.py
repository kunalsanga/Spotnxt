import asyncio
import sys
import os

# Add project root to path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from sqlalchemy import text
from db.session import AsyncSessionLocal

async def alter_db():
    async with AsyncSessionLocal() as session:
        try:
            await session.execute(text("ALTER TABLE brand_profiles ADD COLUMN contact_info VARCHAR(255);"))
            await session.commit()
            print("Successfully added contact_info column.")
        except Exception as e:
            print(f"Error: {e}")

if __name__ == "__main__":
    asyncio.run(alter_db())
