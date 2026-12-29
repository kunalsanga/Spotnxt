import time
import httpx
import subprocess

def test_full_flow():
    print("=== STARTING END-TO-END SYSTEM VERIFICATION ===")
    
    python_exe = "C:\\Users\\kunal sanga\\AppData\\Local\\Programs\\Python\\Python312\\python.exe"
    
    # 1. Start main.py backend on port 8081 via uvicorn directly (no reloader conflict)
    print("1. Booting main.py backend on port 8081...")
    main_proc = subprocess.Popen(
        [python_exe, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8081"]
    )
    
    # 2. Start dashboard_server.py on port 8050
    print("2. Booting dashboard_server.py bridge on port 8050...")
    dash_proc = subprocess.Popen(
        [python_exe, "dashboard_server.py"]
    )
    
    print("Waiting 10s for servers to complete startup...")
    time.sleep(10)
    
    try:
        # 3. Test main backend health directly
        print("3. Testing main.py GET http://127.0.0.1:8081/health...")
        r_main = httpx.get("http://127.0.0.1:8081/health", timeout=5.0)
        print("   Main Backend Health:", r_main.status_code, r_main.json())
        assert r_main.status_code == 200

        # 4. Test Developer Console bridge GET http://127.0.0.1:8050/api/health
        print("4. Testing Developer Console GET http://127.0.0.1:8050/api/health...")
        r_dash = httpx.get("http://127.0.0.1:8050/api/health", timeout=5.0)
        print("   Console Health Proxy:", r_dash.status_code, r_dash.json())
        assert r_dash.status_code == 200
        assert r_dash.json()["success"] == True

        # 5. Test Local Signal Aggregator POST http://127.0.0.1:8050/api/aggregate
        print("5. Testing Local Signal Aggregator POST http://127.0.0.1:8050/api/aggregate...")
        mock_state = {
            "ai_generated_report": {
                "summary": {"health_score": 60, "health_grade": "C"},
                "issues": [{"severity": "warning", "issue": "Low CTR"}],
                "data_table": [{"primary_label": "CTR", "primary_value": "0.9%"}]
            }
        }
        r_agg = httpx.post("http://127.0.0.1:8050/api/aggregate", json=mock_state, timeout=5.0)
        print("   Local Aggregator Status:", r_agg.status_code, "Active Signals:", r_agg.json()["data"]["active_count"])
        assert r_agg.status_code == 200
        assert r_agg.json()["success"] == True

        print("=== ✅ ALL 5 VERIFICATION CHECKS PASSED WITH 100% SUCCESS! ===")

    finally:
        dash_proc.terminate()
        main_proc.terminate()

if __name__ == "__main__":
    test_full_flow()
