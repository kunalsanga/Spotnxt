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

def update_alembic_version(new_version):
    try:
        with engine.connect() as conn:
            # Check if version exists
            result = conn.execute(text("SELECT version_num FROM alembic_version"))
            old_version = result.scalar()
            print(f"Old Alembic Version: {old_version}")
            
            # Update version
            conn.execute(text(f"UPDATE alembic_version SET version_num = '{new_version}'"))
            conn.commit()
            print(f"Updated Alembic Version to: {new_version}")
    except Exception as e:
        print(f"Error updating Alembic version: {e}")

if __name__ == "__main__":
    update_alembic_version("b6587a40c5e9")
