import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import asyncio
import time
from db.session import AsyncSessionLocal
from models.user import User
from models.chat_history import Conversation
from services.chat_history import get_or_create_conversation_async

async def test_conv():
    print("Testing get_or_create_conversation_async...")
    start = time.time()
    async with AsyncSessionLocal() as session:
        user = User(id=1, email="varun.sd16@gmail.com")
        conv = await get_or_create_conversation_async(session, user, conversation_id=None)
        print(f"SUCCESS: Conversation created in {time.time() - start:.2f}s! Conv ID: {conv.id}")

if __name__ == "__main__":
    asyncio.run(test_conv())
