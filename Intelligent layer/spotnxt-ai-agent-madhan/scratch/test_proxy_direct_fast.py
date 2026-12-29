import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import time
import json
import subprocess
import httpx

def test_fast_proxy():
    python_exe = sys.executable
    print("=" * 80)
    print("PROXIED TASK TRIGGER TEST VIA BRIDGE (PORT 8050 -> 8081)")
    print("=" * 80)
    
    print("1. Launching main.py on port 8081...")
    main_proc = subprocess.Popen(
        [python_exe, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8081"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1
    )
    
    print("2. Launching dashboard_server.py on port 8050...")
    dash_proc = subprocess.Popen(
        [python_exe, "dashboard_server.py"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1
    )
    
    print("Polling http://127.0.0.1:8081/health until backend is fully READY...")
    for poll_num in range(40):
        try:
            r = httpx.get("http://127.0.0.1:8081/health", timeout=2.0)
            if r.status_code == 200:
                print(f"\n[SUCCESS] BACKEND READY ON POLL #{poll_num+1}!")
                break
        except Exception:
            pass
        print(".", end="", flush=True)
        time.sleep(1)
        
    try:
        from jose import jwt
        from config import settings
        dev_token = jwt.encode({"user_id": 1}, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {dev_token}"
        }
        
        payload = {
            "ad_account_id": "act_123456789",
            "requirement": "Run complete audit on my ad account and analyze creative fatigue",
            "conversation_id": 1398,
            "config": {"task_type": "ANALYSIS"}
        }
        
        print("\nPOSTing to http://127.0.0.1:8050/api/proxy/task/async...")
        start_time = time.time()
        r_async = httpx.post("http://127.0.0.1:8050/api/proxy/task/async", json=payload, headers=headers, timeout=60.0)
        print(f"\nResponse Status Code: {r_async.status_code} in {time.time() - start_time:.2f}s")
        print("Response JSON:")
        print(json.dumps(r_async.json(), indent=2))
        
    finally:
        print("\n" + "=" * 80)
        print("MAIN.PY BACKEND PROCESS LOGS")
        print("=" * 80)
        main_proc.terminate()
        stdout, _ = main_proc.communicate()
        print(stdout)
        dash_proc.terminate()

if __name__ == "__main__":
    test_fast_proxy()
