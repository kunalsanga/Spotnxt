import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import asyncio
import time
from db.session import AsyncSessionLocal
from models.user import User
from services.chat_history import get_or_create_conversation_async, add_message_to_conversation_async
from services.agent.agent_task_service import create_task_async

async def debug_route_hang():
    print("=" * 80)
    print("DEBUGGING ROUTE STEP-BY-STEP EXECUTION LATENCY")
    print("=" * 80)
    
    async with AsyncSessionLocal() as db:
        user = User(id=1, email="varun.sd16@gmail.com", is_active=True, is_verified=True, is_trial=True)
        
        # STEP 1: get_or_create_conversation_async
        print("STEP 1: Executing get_or_create_conversation_async...")
        t0 = time.time()
        conv = await get_or_create_conversation_async(db, user, conversation_id=1398)
        print(f"[SUCCESS] STEP 1 COMPLETE in {time.time() - t0:.2f}s! Conversation ID: {conv.id}")
        
        # STEP 2: add_message_to_conversation_async
        print("\nSTEP 2: Executing add_message_to_conversation_async...")
        t1 = time.time()
        await add_message_to_conversation_async(db, user, conv.id, role="user", content="Run complete audit")
        print(f"[SUCCESS] STEP 2 COMPLETE in {time.time() - t1:.2f}s!")
        
        # STEP 3: create_task_async
        print("\nSTEP 3: Executing create_task_async...")
        t2 = time.time()
        task = await create_task_async(db, user_id=user.id, conversation_id=conv.id, status="QUEUED", task_type="ANALYSIS", ad_account_id="act_123456789")
        print(f"[SUCCESS] STEP 3 COMPLETE in {time.time() - t2:.2f}s! Task ID: {task.id}")

if __name__ == "__main__":
    asyncio.run(debug_route_hang())
