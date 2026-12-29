import asyncio
import json
from db.session import AsyncSessionLocal
from sqlalchemy import text

async def fetch():
    async with AsyncSessionLocal() as session:
        res = await session.execute(text("SELECT initial_requirement FROM agent_tasks WHERE id='e9ebcd03-629b-4ccd-8580-bfd21bbc6661'"))
        row = res.fetchone()
        if row:
            payload = row[0]
            if isinstance(payload, str):
                payload = json.loads(payload)
            print(json.dumps(payload, indent=2)[:3000])
        else:
            print("Task not found.")

if __name__ == "__main__":
    asyncio.run(fetch())
