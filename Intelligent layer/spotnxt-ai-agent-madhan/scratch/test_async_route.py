import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import time
import json
from fastapi.testclient import TestClient
from main import app
from jose import jwt
from config import settings

def test_async_route_direct():
    client = TestClient(app)
    dev_token = jwt.encode({"user_id": 1}, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {dev_token}"
    }
    payload = {
        "ad_account_id": "act_123456789",
        "requirement": "Run complete audit on my ad account and analyze creative fatigue",
        "conversation_id": None, # Test with None to trigger new conversation creation
        "config": {"task_type": "ANALYSIS"}
    }
    
    print("Testing POST /api/agent/task/async with TestClient...")
    start = time.time()
    r = client.post("/api/agent/task/async", json=payload, headers=headers)
    print(f"Direct Response Status Code: {r.status_code} in {time.time() - start:.2f}s")
    print("Direct Response Body:")
    print(json.dumps(r.json(), indent=2))

if __name__ == "__main__":
    test_async_route_direct()
