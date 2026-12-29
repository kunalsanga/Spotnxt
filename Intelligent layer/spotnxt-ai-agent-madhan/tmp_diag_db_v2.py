import os
import sys
from sqlalchemy import create_engine, inspect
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

inspector = inspect(engine)
tables = inspector.get_table_names()
print(f"Tables in DB: {tables}")

for table in ["async_jobs", "meta_audiences", "meta_ad_accounts"]:
    if table in tables:
        print(f"\nTable '{table}' exists.")
        columns = [c["name"] for c in inspector.get_columns(table)]
        print(f"Columns: {columns}")
    else:
        print(f"\nTable '{table}' does NOT exist.")
