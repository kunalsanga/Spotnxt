import os
import sys
from sqlalchemy import create_engine, inspect, text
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

def inspect_table(table_name):
    inspector = inspect(engine)
    if not inspector.has_table(table_name):
        print(f"Table '{table_name}' does not exist.")
        return
    
    columns = inspector.get_columns(table_name)
    print(f"\nColumns in '{table_name}' table ({len(columns)}):")
    for col in columns:
        print(f"- {col['name']} ({col['type']})")

def get_alembic_version():
    try:
        with engine.connect() as conn:
            result = conn.execute(text("SELECT version_num FROM alembic_version"))
            version = result.scalar()
            print(f"\nCurrent Alembic Version: {version}")
            return version
    except Exception as e:
        print(f"\nError fetching Alembic version: {e}")
        return None

if __name__ == "__main__":
    inspect_table("meta_ad_accounts")
    get_alembic_version()
