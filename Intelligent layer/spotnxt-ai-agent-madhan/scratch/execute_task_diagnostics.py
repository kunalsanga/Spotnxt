import os
import sys
import time
import json
import subprocess
import httpx

def run_diagnostics():
    python_exe = sys.executable
    print("=" * 80)
    print("TASK 1: BOOTING BOTH SERVERS & VERIFYING LIFECYCLE")
    print("=" * 80)
    
    # 1. Start main.py backend on port 8081 via uvicorn directly
    print("Launching main.py on port 8081...")
    main_proc = subprocess.Popen(
        [python_exe, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8081"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1
    )
    
    # 2. Start dashboard_server.py on port 8050
    print("Launching dashboard_server.py on port 8050...")
    dash_proc = subprocess.Popen(
        [python_exe, "dashboard_server.py"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1
    )
    
    print("Waiting 20 seconds for full application startup & DB connection...")
    time.sleep(20)
    
    # Verify processes are alive
    print(f"main.py process alive: {main_proc.poll() is None} (PID: {main_proc.pid})")
    print(f"dashboard_server.py process alive: {dash_proc.poll() is None} (PID: {dash_proc.pid})")
    
    print("\n" + "=" * 80)
    print("TASK 3: RUNTIME ENVIRONMENT & CONFIGURATION VALUES")
    print("=" * 80)
    from dotenv import load_dotenv
    load_dotenv('.env', override=True)
    print(f"Runtime os.getenv('BACKEND_URL'): {os.getenv('BACKEND_URL')}")
    
    print("\n" + "=" * 80)
    print("TASK 2 & TASK 9: HTTP ENDPOINT VERIFICATION")
    print("=" * 80)

    # GET /api/config from dashboard_server (port 8050)
    try:
        r_config = httpx.get("http://127.0.0.1:8050/api/config", timeout=5.0)
        print("GET http://127.0.0.1:8050/api/config EXACT RESPONSE:")
        print(json.dumps(r_config.json(), indent=2))
    except Exception as e:
        print(f"GET /api/config FAILED: {e}")

    # GET /health directly from main backend (port 8081)
    try:
        r_direct = httpx.get("http://127.0.0.1:8081/health", timeout=5.0)
        print("\nGET http://127.0.0.1:8081/health (DIRECT) EXACT RESPONSE:")
        print(json.dumps(r_direct.json(), indent=2))
    except Exception as e:
        print(f"\nGET http://127.0.0.1:8081/health (DIRECT) FAILED: {e}")

    # GET /api/health from dashboard_server (port 8050)
    try:
        r_health = httpx.get("http://127.0.0.1:8050/api/health", timeout=5.0)
        print("\nGET http://127.0.0.1:8050/api/health (PROXIED) EXACT RESPONSE:")
        print(json.dumps(r_health.json(), indent=2))
    except Exception as e:
        print(f"\nGET http://127.0.0.1:8050/api/health (PROXIED) FAILED: {e}")

    print("\n" + "=" * 80)
    print("TASK 7 & TASK 8: PROXY TASK ASYNC EXECUTION & LOG INSPECTION")
    print("=" * 80)
    
    payload = {
        "ad_account_id": "act_123456789",
        "requirement": "Run complete audit on my ad account and analyze creative fatigue",
        "conversation_id": 1,
        "config": {"task_type": "ANALYSIS"}
    }
    
    try:
        r_proxy = httpx.post("http://127.0.0.1:8050/api/proxy/task/async", json=payload, timeout=15.0)
        print("POST http://127.0.0.1:8050/api/proxy/task/async EXACT RESPONSE:")
        print(f"Status Code: {r_proxy.status_code}")
        print(json.dumps(r_proxy.json(), indent=2))
    except Exception as e:
        print(f"POST /api/proxy/task/async EXCEPTION: {e}")

    # GET /api/logs
    try:
        r_logs = httpx.get("http://127.0.0.1:8050/api/logs", timeout=5.0)
        print("\nGET http://127.0.0.1:8050/api/logs EXACT RESPONSE:")
        print(json.dumps(r_logs.json(), indent=2))
    except Exception as e:
        print(f"\nGET /api/logs FAILED: {e}")

    print("\n" + "=" * 80)
    print("CLEANING UP PROCESSES")
    print("=" * 80)
    dash_proc.terminate()
    main_proc.terminate()
    print("System diagnostics complete.")

if __name__ == "__main__":
    run_diagnostics()
