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

def check_columns():
    try:
        with engine.connect() as conn:
            query = text("""
                SELECT column_name, data_type 
                FROM information_schema.columns 
                WHERE table_name = 'meta_ad_accounts' 
                AND table_schema = 'public'
                ORDER BY ordinal_position
            """)
            result = conn.execute(query)
            cols = result.all()
            print("Columns in meta_ad_accounts:")
            for col in cols:
                print(f" - {col[0]} ({col[1]})")
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    check_columns()
