import sys
import os
from sqlalchemy import create_engine, text

sys.path.append(os.getcwd())
from config import settings

def force_create():
    database_url = settings.SYNC_DATABASE_URL
    engine = create_engine(database_url)
    
    # Simple raw SQL for Postgres
    # Checking if table exists or just create if not exists
    sql = """
    CREATE TABLE IF NOT EXISTS partners (
        id SERIAL PRIMARY KEY,
        name VARCHAR NOT NULL,
        email VARCHAR NOT NULL UNIQUE,
        status VARCHAR DEFAULT 'pending',
        joined_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
    );
    """
    
    with engine.connect() as conn:
        conn.execute(text(sql))
        conn.commit()
    print("Partners table created (if not exists).")

if __name__ == "__main__":
    force_create()
