import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import time
import json
import subprocess
import httpx

def execute_clean_run():
    python_exe = sys.executable
    print("=" * 80)
    print("STEP 1 & 2: LAUNCHING MAIN.PY & WAITING FOR 200 OK HEALTH STATUS")
    print("=" * 80)
    
    main_proc = subprocess.Popen(
        [python_exe, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8081"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1
    )
    
    dash_proc = subprocess.Popen(
        [python_exe, "dashboard_server.py"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1
    )
    
    backend_healthy = False
    print("Polling http://127.0.0.1:8081/health until backend is fully READY...")
    for poll_num in range(60):
        try:
            r = httpx.get("http://127.0.0.1:8081/health", timeout=2.0)
            if r.status_code == 200:
                print(f"\n[SUCCESS] BACKEND IS READY ON POLL #{poll_num+1}! Health: {r.json()}")
                backend_healthy = True
                break
        except Exception:
            pass
        print(".", end="", flush=True)
        time.sleep(1)
        
    if not backend_healthy:
        print("\n[FAILED] Backend failed to become healthy within 60 seconds.")
        main_proc.terminate()
        dash_proc.terminate()
        return

    print("\n" + "=" * 80)
    print("STEP 3 & 4: TRIGGERING 'RUN BACKEND AUDIT' AFTER BACKEND IS HEALTHY")
    print("=" * 80)
    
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
        "conversation_id": 1398, # Using existing conversation 1398
        "config": {"task_type": "ANALYSIS"}
    }
    
    print("POSTing to http://127.0.0.1:8050/api/proxy/task/async...")
    start_time = time.time()
    try:
        r_async = httpx.post("http://127.0.0.1:8050/api/proxy/task/async", json=payload, headers=headers, timeout=60.0)
        print(f"Response Status Code: {r_async.status_code} in {time.time() - start_time:.2f}s")
        print("Response JSON:")
        print(json.dumps(r_async.json(), indent=2))
    except Exception as e:
        print(f"Exception triggering audit: {e}")

    # Allow 10s for background task execution logs
    time.sleep(10)

    print("\n" + "=" * 80)
    print("BACKEND TERMINAL LOG OUTPUT FROM POST /api/agent/task/async")
    print("=" * 80)
    
    main_proc.terminate()
    dash_proc.terminate()
    
    stdout, _ = main_proc.communicate()
    
    lines = stdout.splitlines()
    post_idx = -1
    for i, line in enumerate(lines):
        if "POST /api/agent/task/async" in line:
            post_idx = i
            break
            
    if post_idx != -1:
        print("\n".join(lines[post_idx:]))
    else:
        print("\nFULL BACKEND LOGS:")
        print(stdout)

if __name__ == "__main__":
    execute_clean_run()
