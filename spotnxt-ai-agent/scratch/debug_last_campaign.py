from db.session import SessionLocal
from sqlalchemy import text
import json
import logging

def check_latest_campaign():
    with SessionLocal() as session:
        result = session.execute(
            text("SELECT id, user_edited_params, fb_campaign_id, status, created_at FROM campaign_publish_log ORDER BY created_at DESC LIMIT 2")
        )
        rows = result.fetchall()
        for row in rows:
            print(f"Log ID: {row[0]} | Campaign ID: {row[2]} | Status: {row[3]} | Created: {row[4]}")
            params = row[1]
            if isinstance(params, str):
                try:
                    params = json.loads(params)
                except Exception:
                    pass
            
            if isinstance(params, dict):
                ad_sets = params.get("ad_sets", [])
                print(f"Ad Sets: {len(ad_sets)}")
                for i, ad_set in enumerate(ad_sets):
                    print(f"  Ad Set {i+1} Targeting: {json.dumps(ad_set.get('targeting'), indent=2)}")
                    print(f"  Ad Set {i+1} Interests: {json.dumps(ad_set.get('targeting', {}).get('interests'), indent=2)}")
            print("-" * 50)

if __name__ == "__main__":
    check_latest_campaign()
