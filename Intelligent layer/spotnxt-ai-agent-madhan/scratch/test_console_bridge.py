import sys
from fastapi.testclient import TestClient
from dashboard_server import app

def test_endpoints():
    client = TestClient(app)
    print("Testing GET /api/config...")
    r1 = client.get("/api/config")
    print("Config response:", r1.status_code, r1.json())
    assert r1.status_code == 200

    print("Testing GET /api/health...")
    r2 = client.get("/api/health")
    print("Health response:", r2.status_code, r2.json())

    print("Testing POST /api/aggregate...")
    mock_state = {
        "ai_generated_report": {
            "summary": {"health_score": 75, "health_grade": "B"},
            "issues": [{"severity": "warning", "issue": "High CPC"}],
            "data_table": [{"primary_label": "CTR", "primary_value": "1.1%"}]
        }
    }
    r3 = client.post("/api/aggregate", json=mock_state)
    print("Aggregate response:", r3.status_code, r3.json()["success"])
    assert r3.json()["success"] == True

    print("Testing GET /api/logs...")
    r4 = client.get("/api/logs")
    print("Logs count:", len(r4.json()["data"]))
    print("ALL TESTS PASSED SUCCESSFULLY!")

if __name__ == "__main__":
    test_endpoints()
