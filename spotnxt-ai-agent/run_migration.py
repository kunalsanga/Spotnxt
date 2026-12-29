import sys
import os

# Add the project root to sys.path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from sqlalchemy import create_engine, text
from config import settings
from scripts.migrate_channel_partner import MIGRATION_SQL

def run_migration():
    db_url = settings.SYNC_DATABASE_URL
    print(f"Connecting to {db_url.split('@')[-1] if '@' in db_url else 'database'}...")
    engine = create_engine(db_url)
    
    with engine.begin() as conn:
        print("Executing migration SQL...")
        conn.execute(text(MIGRATION_SQL))
        
    print("Migration executed successfully!")

if __name__ == "__main__":
    run_migration()
