import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import time
import json
import subprocess
import httpx

def run_task_audit():
    python_exe = sys.executable
    print("=" * 80)
    print("SPOTNXT INTELLIGENCE LAYER - SINGLE TASK AUDIT TEST")
    print("=" * 80)
    
    # 1. Start main.py on port 8081
    print("1. Launching main.py on port 8081...")
    main_proc = subprocess.Popen(
        [python_exe, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8081"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1
    )
    
    # 2. Start dashboard_server.py on port 8050
    print("2. Launching dashboard_server.py bridge on port 8050...")
    dash_proc = subprocess.Popen(
        [python_exe, "dashboard_server.py"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1
    )
    
    print("Waiting 25 seconds for application startup...")
    time.sleep(25)
    
    try:
        # STEP 1: POST /api/proxy/task/async
        print("\n" + "=" * 80)
        print("STEP 1: POST /api/proxy/task/async")
        print("=" * 80)
        
        payload = {
            "ad_account_id": "act_123456789",
            "requirement": "Run complete audit on my ad account and analyze creative fatigue",
            "conversation_id": 1,
            "config": {"task_type": "ANALYSIS"}
        }
        
        print("REQUEST PAYLOAD:")
        print(json.dumps(payload, indent=2))
        
        # Generates local dev JWT token
        from jose import jwt
        from config import settings
        dev_token = jwt.encode({"user_id": 1}, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {dev_token}"
        }
        
        r_async = httpx.post("http://127.0.0.1:8050/api/proxy/task/async", json=payload, headers=headers, timeout=60.0)
        print(f"\nRESPONSE STATUS: {r_async.status_code}")
        async_json = r_async.json()
        print("RESPONSE JSON:")
        print(json.dumps(async_json, indent=2))
        
        if not async_json.get("success") or not async_json.get("data") or "task_id" not in async_json["data"]:
            print("Task creation failed. Stopping.")
            return

        task_id = async_json["data"]["task_id"]
        print(f"\nEXTRACTED TASK ID: {task_id}")

        # STEP 2: SSE STREAMING (GET /api/proxy/stream/{task_id})
        print("\n" + "=" * 80)
        print(f"STEP 2: SSE STREAMING (GET /api/proxy/stream/{task_id})")
        print("=" * 80)
        
        try:
            with httpx.Client(timeout=30.0) as client:
                with client.stream("GET", f"http://127.0.0.1:8050/api/proxy/stream/{task_id}", headers=headers) as response:
                    print(f"SSE HTTP Status: {response.status_code}")
                    for line in response.iter_lines():
                        if line:
                            print(f"SSE Event Packet: {line}")
                            if "completed" in line or "failed" in line:
                                break
        except Exception as e:
            print(f"SSE stream packet collection ended: {e}")

        # STEP 3: POLL TASK STATUS SNAPSHOT UNTIL COMPLETED
        print("\n" + "=" * 80)
        print("STEP 3: POLLING GET /api/proxy/task/{task_id}/status UNTIL COMPLETED")
        print("=" * 80)
        
        status = "QUEUED"
        for attempts in range(20):
            r_status = httpx.get(f"http://127.0.0.1:8050/api/proxy/task/{task_id}/status", headers=headers, timeout=10.0)
            status_json = r_status.json()
            status = status_json.get("data", {}).get("status") if status_json.get("data") else "UNKNOWN"
            print(f"Poll #{attempts+1}: Task Status = {status}")
            if status in ("COMPLETED", "FAILED"):
                break
            time.sleep(3)

        # STEP 4: GET TASK RESULT
        print("\n" + "=" * 80)
        print("STEP 4: GET /api/proxy/task/{task_id}/result")
        print("=" * 80)
        
        r_result = httpx.get(f"http://127.0.0.1:8050/api/proxy/task/{task_id}/result", headers=headers, timeout=15.0)
        print(f"Result Status Code: {r_result.status_code}")
        print("COMPLETE TASK RESULT JSON:")
        print(json.dumps(r_result.json(), indent=2))

        print("\n" + "=" * 80)
        print("BACKEND AUDIT EXECUTION TEST COMPLETE")
        print("=" * 80)

    finally:
        dash_proc.terminate()
        main_proc.terminate()

if __name__ == "__main__":
    run_task_audit()
