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

def drop_conflicting_indexes():
    indexes = [
        "ix_ad_set_daily_summary_ad_set_id",
        "ix_ad_set_daily_summary_date",
        "ix_ad_set_daily_summary_id"
    ]
    try:
        with engine.connect() as conn:
            for idx in indexes:
                print(f"Dropping index: {idx}")
                conn.execute(text(f"DROP INDEX IF EXISTS {idx}"))
            conn.commit()
            print("Dropped all conflicting indexes.")
    except Exception as e:
        print(f"Error dropping indexes: {e}")

if __name__ == "__main__":
    drop_conflicting_indexes()
