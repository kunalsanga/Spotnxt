import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import time
import json
from fastapi.testclient import TestClient
from dashboard_server import app as dash_app
from jose import jwt
from config import settings

def test_proxy_direct():
    print("=" * 80)
    print("TESTING PROXY TASK ASYNC DIRECTLY WITH FASTAPI TESTCLIENT")
    print("=" * 80)
    
    dash_client = TestClient(dash_app)
    dev_token = jwt.encode({"user_id": 1}, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {dev_token}"
    }
    
    payload = {
        "ad_account_id": "act_123456789",
        "requirement": "Run complete audit on my ad account and analyze creative fatigue",
        "conversation_id": 1,
        "config": {"task_type": "ANALYSIS"}
    }
    
    print("\nSending POST /api/proxy/task/async to console bridge...")
    start = time.time()
    r = dash_client.post("/api/proxy/task/async", json=payload, headers=headers)
    print(f"Status Code: {r.status_code} in {time.time() - start:.2f}s")
    print("Response JSON:")
    print(json.dumps(r.json(), indent=2))

if __name__ == "__main__":
    test_proxy_direct()
