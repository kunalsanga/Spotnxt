import sys
import os
from sqlalchemy import create_engine, text

# Ensure we can import from the root directory
sys.path.append(os.getcwd())
from config import settings

def migrate():
    print("Migrating: Adding workspace_name to users table...")
    
    database_url = settings.SYNC_DATABASE_URL
    if not database_url:
        print("Error: SYNC_DATABASE_URL not found.")
        return

    engine = create_engine(database_url)
    
    # Raw SQL to add column if it doesn't exist
    sql = """
    ALTER TABLE users ADD COLUMN IF NOT EXISTS workspace_name VARCHAR;
    """
    
    try:
        with engine.connect() as conn:
            conn.execute(text(sql))
            conn.commit()
        print("✅ Successfully added 'workspace_name' column to 'users' table.")
    except Exception as e:
        print(f"❌ Error during migration: {e}")

if __name__ == "__main__":
    migrate()
