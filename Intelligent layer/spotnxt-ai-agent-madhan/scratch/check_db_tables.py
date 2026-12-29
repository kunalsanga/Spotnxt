import os
import sys
from sqlalchemy import create_engine, inspect
from dotenv import load_dotenv

# Add current directory to path so we can import models
sys.path.append(os.getcwd())

# Load .env
load_dotenv()

# Get DB URL
db_url = os.environ.get("SYNC_DATABASE_URL")
if not db_url:
    print("SYNC_DATABASE_URL not set in .env")
    sys.exit(1)

# Import models to register them with Base.metadata
try:
    from models import Base
    print("Successfully imported models and Base.")
except ImportError as e:
    print(f"Error importing models: {e}")
    sys.exit(1)

# Create engine
try:
    connect_args = {"prepare_threshold": None}
    engine = create_engine(db_url, connect_args=connect_args)
    inspector = inspect(engine)
    existing_tables = inspector.get_table_names()
    print(f"Connected to database. Found {len(existing_tables)} existing tables.")
except Exception as e:
    print(f"Error connecting to database: {e}")
    sys.exit(1)

# Get expected tables from metadata
expected_tables = Base.metadata.tables.keys()
print(f"Expected {len(expected_tables)} tables based on models.")

missing_tables = []
for table in expected_tables:
    if table not in existing_tables:
        missing_tables.append(table)

if not missing_tables:
    print("\n[OK] All expected tables are present in the database.")
else:
    print(f"\n[ERROR] Missing {len(missing_tables)} tables:")
    for table in sorted(missing_tables):
        print(f"- {table}")

print("\nExisting tables in database:")
for table in sorted(existing_tables):
    if table in expected_tables:
        print(f" [OK] {table}")
    else:
        print(f" [EXTRA] {table} (not in models)")
