import requests
import json

base_url = "http://localhost:9868"
print(f"Probing {base_url}...")

# 1. Try to get swagger or OpenAPI schema
try:
    print("\n--- root ---")
    print(requests.get(f"{base_url}/").text[:200])
except Exception as e: print(e)

try:
    print("\n--- /docs ---")
    print(requests.get(f"{base_url}/docs").text[:200])
except Exception as e: print(e)

try:
    print("\n--- /schema ---")
    print(requests.get(f"{base_url}/schema").text[:200])
except Exception as e: print(e)

# 2. Get active tabs
try:
    print("\n--- /instances ---")
    instances = requests.get(f"{base_url}/instances").json()
    print(json.dumps(instances, indent=2))
    
    if instances:
        iid = instances[0].get('id')
        print(f"\n--- /instances/{iid}/tabs ---")
        tabs = requests.get(f"{base_url}/instances/{iid}/tabs").json()
        print(json.dumps(tabs, indent=2))
        
        if tabs:
            tid = tabs[0].get('id')
            print(f"\n--- Tab {tid} Endpoints Guessing ---")
            
            # Try /html
            res = requests.get(f"{base_url}/tabs/{tid}/html")
            print(f"/html status: {res.status_code}")
            
            # Try /dom
            res = requests.get(f"{base_url}/tabs/{tid}/dom")
            print(f"/dom status: {res.status_code}")
            
            # Try /evaluate
            res = requests.post(f"{base_url}/tabs/{tid}/evaluate", json={"expression": "document.body.innerHTML"})
            print(f"/evaluate status: {res.status_code}")
            
            # Try /execute
            res = requests.post(f"{base_url}/tabs/{tid}/execute", json={"script": "return document.title"})
            print(f"/execute status: {res.status_code}")
except Exception as e:
    print(e)
