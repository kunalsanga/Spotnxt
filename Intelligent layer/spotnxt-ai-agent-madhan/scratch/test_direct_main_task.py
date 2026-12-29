import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import time
import json
import subprocess
import httpx

def test_direct_main():
    python_exe = sys.executable
    print("=" * 80)
    print("DIRECT TASK TRIGGER TEST ON MAIN.PY (PORT 8081)")
    print("=" * 80)
    
    print("Launching main.py on port 8081...")
    main_proc = subprocess.Popen(
        [python_exe, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8081"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1
    )
    
    print("Polling http://127.0.0.1:8081/health until backend is fully READY...")
    for poll_num in range(60):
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
        
        print("\nPOSTing directly to http://127.0.0.1:8081/api/agent/task/async...")
        start_time = time.time()
        r = httpx.post("http://127.0.0.1:8081/api/agent/task/async", json=payload, headers=headers, timeout=60.0)
        print(f"\nResponse Status Code: {r.status_code} in {time.time() - start_time:.2f}s")
        print("Response JSON:")
        print(json.dumps(r.json(), indent=2))
        
    finally:
        print("\n" + "=" * 80)
        print("BACKEND TERMINAL LOG OUTPUT")
        print("=" * 80)
        main_proc.terminate()
        stdout, _ = main_proc.communicate()
        print(stdout)

if __name__ == "__main__":
    test_direct_main()
