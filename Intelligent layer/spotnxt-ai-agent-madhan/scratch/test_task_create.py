import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import asyncio
import time
from db.session import AsyncSessionLocal
from services.agent.agent_task_service import create_task_async

async def test_task_creation():
    print("Testing create_task_async...")
    start = time.time()
    async with AsyncSessionLocal() as session:
        task = await create_task_async(
            session,
            user_id=1,
            conversation_id=1398,
            status="QUEUED",
            task_type="ANALYSIS",
            ad_account_id="act_123456789"
        )
        print(f"SUCCESS: Task created in {time.time() - start:.2f}s! Task ID: {task.id}")

if __name__ == "__main__":
    asyncio.run(test_task_creation())
