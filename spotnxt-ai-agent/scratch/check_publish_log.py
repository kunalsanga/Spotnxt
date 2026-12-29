from db.session import SessionLocal
from sqlalchemy import text
import json

def query_db():
    with SessionLocal() as session:
        result = session.execute(
            text("SELECT id, user_edited_params FROM campaign_publish_log ORDER BY created_at DESC LIMIT 1")
        )
        row = result.fetchone()
        if row:
            print(f"Log ID: {row[0]}")
            params = row[1]
            if isinstance(params, str):
                params = json.loads(params)
            print(f"Objective: {params.get('objective')}")
            print(f"Application ID: {params.get('application_id')}")
            print(f"Object Store URL: {params.get('object_store_url')}")
        else:
            print("No logs found.")

if __name__ == "__main__":
    query_db()
