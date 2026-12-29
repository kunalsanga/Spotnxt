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

def check_relation(relname):
    try:
        with engine.connect() as conn:
            query = text("SELECT relname FROM pg_class WHERE relname = :relname")
            result = conn.execute(query, {"relname": relname})
            rows = result.all()
            print(f"Relation '{relname}' found: {rows}")
            
            if rows:
                print(f"Relation exists! Type: {rows}")
                # Check what kind of relation it is
                query_detail = text("SELECT relname, relkind FROM pg_class WHERE relname = :relname")
                result_detail = conn.execute(query_detail, {"relname": relname})
                print(f"Details: {result_detail.all()}")
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    check_relation("ix_ad_set_daily_summary_ad_set_id")
    check_relation("ix_ad_set_daily_summary_date")
    check_relation("ix_ad_set_daily_summary_id")
