import requests
import time
import json

endpoint = "http://localhost:9870"
session = requests.Session()

try:
    session.post(f"{endpoint}/launch", timeout=10)
    url = "https://www.facebook.com/ads/library/?active_status=all&ad_type=all&country=ALL&q=Stripe&search_type=page"
    print("Navigating...")
    res = session.post(f"{endpoint}/navigate", json={"url": url}, timeout=20)
    print("Status:", res.status_code)
    time.sleep(10)
    
    print("Capturing snapshot...")
    snap = session.get(f"{endpoint}/snapshot", timeout=30)
    with open("raw_snapshot.json", "w", encoding="utf-8") as f:
        json.dump(snap.json(), f, indent=2)
    print("Saved to raw_snapshot.json")
    
    session.post(f"{endpoint}/tabs/close", timeout=5)
except Exception as e:
    print("Error:", e)
