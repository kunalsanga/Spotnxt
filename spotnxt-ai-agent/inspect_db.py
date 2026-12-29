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

# Remove prepare_threshold if present (just in case, though I reverted it)
if "prepare_threshold" in db_url:
    pass 

# Create engine
# We need to handle the prepare_threshold arg if we want to be safe, but since I reverted .env, it should be fine.
# If I need to pass connect_args:
connect_args = {"prepare_threshold": None}
engine = create_engine(db_url, connect_args=connect_args)

inspector = inspect(engine)
columns = inspector.get_columns("users")

print(f"Columns in 'users' table ({len(columns)}):")
column_names = [c["name"] for c in columns]
for col in columns:
    print(f"- {col['name']} ({col['type']})")

expected_columns = [
    "workspace_name",
    "is_trial",
    "trial_start",
    "trial_end",
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "first_touch"
]

print("\nMissing expected columns:")
for expected in expected_columns:
    if expected not in column_names:
        print(f"- {expected}")
    else:
        print(f"  (Found {expected})")
