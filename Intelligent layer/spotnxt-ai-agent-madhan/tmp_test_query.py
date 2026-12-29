import os
import sys
from sqlalchemy import create_engine, text
from dotenv import load_dotenv

# Load .env
load_dotenv()

# Get DB URL
db_url = os.environ.get("SYNC_DATABASE_URL")
if not db_url:
    print("SYNC_DATABASE_URL not set")
    sys.exit(1)

# Create engine
connect_args = {"prepare_threshold": None}
engine = create_engine(db_url, connect_args=connect_args)

def test_query():
    try:
        with engine.connect() as conn:
            result = conn.execute(text("SELECT id, pixel_id FROM meta_ad_accounts LIMIT 1"))
            row = result.fetchone()
            print(f"Success! Row: {row}")
    except Exception as e:
        print(f"Error querying meta_ad_accounts: {e}")

if __name__ == "__main__":
    test_query()
