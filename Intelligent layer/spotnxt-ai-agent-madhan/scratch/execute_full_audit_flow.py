import sys
import time
import json
import subprocess
import httpx

def execute_full_audit():
    python_exe = sys.executable
    print("=" * 80)
    print("EXECUTING COMPLETE END-TO-END BACKEND AUDIT FLOW")
    print("=" * 80)
    
    # 1. Start main.py backend on port 8081
    print("1. Booting main.py on port 8081...")
    main_proc = subprocess.Popen(
        [python_exe, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8081"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1
    )
    
    # 2. Start dashboard_server.py on port 8050
    print("2. Booting dashboard_server.py bridge on port 8050...")
    dash_proc = subprocess.Popen(
        [python_exe, "dashboard_server.py"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1
    )
    
    print("Waiting 20 seconds for full application startup & Supabase DB connection...")
    time.sleep(20)
    
    try:
        # STEP 1: POST /api/proxy/task/async
        print("\n" + "=" * 80)
        print("STEP 1: TRIGGERING TASK ASYNC VIA PROXY")
        print("=" * 80)
        
        payload = {
            "ad_account_id": "act_123456789",
            "requirement": "Run complete audit on my ad account and analyze creative fatigue",
            "conversation_id": 1,
            "config": {"task_type": "ANALYSIS"}
        }
        
        print("Request Payload:", json.dumps(payload, indent=2))
        
        r_async = httpx.post("http://127.0.0.1:8050/api/proxy/task/async", json=payload, timeout=60.0)
        print(f"\nResponse Status: {r_async.status_code}")
        async_json = r_async.json()
        print("Response JSON:")
        print(json.dumps(async_json, indent=2))
        
        if not async_json.get("success") or not async_json.get("data") or "task_id" not in async_json["data"]:
            print("Task creation failed. Stopping.")
            return

        task_id = async_json["data"]["task_id"]
        print(f"\nEXTRACTED TASK ID: {task_id}")

        # STEP 2: SSE STREAMING (GET /api/proxy/stream/{task_id})
        print("\n" + "=" * 80)
        print(f"STEP 2: CONNECTING TO SSE STREAM (/api/proxy/stream/{task_id})")
        print("=" * 80)
        
        with httpx.Client(timeout=30.0) as client:
            try:
                with client.stream("GET", f"http://127.0.0.1:8050/api/proxy/stream/{task_id}") as response:
                    print(f"SSE HTTP Status: {response.status_code}")
                    for line in response.iter_lines():
                        if line:
                            print(f"SSE Event Packet: {line}")
                            if "completed" in line or "failed" in line:
                                break
            except Exception as e:
                print(f"SSE Streaming finished or disconnected: {e}")

        # STEP 3: POLL TASK STATUS SNAPSHOT
        print("\n" + "=" * 80)
        print("STEP 3: POLLING TASK STATUS UNTIL COMPLETED")
        print("=" * 80)
        
        status = "QUEUED"
        for attempts in range(15):
            r_status = httpx.get(f"http://127.0.0.1:8050/api/proxy/task/{task_id}/status", timeout=10.0)
            status_json = r_status.json()
            status = status_json.get("data", {}).get("status") if status_json.get("data") else "UNKNOWN"
            print(f"Poll #{attempts+1}: Task Status = {status}")
            if status in ("COMPLETED", "FAILED"):
                break
            time.sleep(3)

        # STEP 4: GET TASK RESULT
        print("\n" + "=" * 80)
        print("STEP 4: RETRIEVING FINAL TASK RESULT JSON")
        print("=" * 80)
        
        r_result = httpx.get(f"http://127.0.0.1:8050/api/proxy/task/{task_id}/result", timeout=15.0)
        print(f"Result Status Code: {r_result.status_code}")
        print("COMPLETE TASK RESULT JSON:")
        print(json.dumps(r_result.json(), indent=2))

        print("\n" + "=" * 80)
        print("END-TO-END BACKEND AUDIT EXECUTION COMPLETE")
        print("=" * 80)

    finally:
        dash_proc.terminate()
        main_proc.terminate()

if __name__ == "__main__":
    execute_full_audit()
