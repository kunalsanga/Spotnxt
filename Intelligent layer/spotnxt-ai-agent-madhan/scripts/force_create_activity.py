import sys
import os
from sqlalchemy import create_engine, text

sys.path.append(os.getcwd())
from config import settings

def force_create():
    database_url = settings.SYNC_DATABASE_URL
    engine = create_engine(database_url)
    
    sql = """
    CREATE TABLE IF NOT EXISTS activity_logs (
        id SERIAL PRIMARY KEY,
        user_id INTEGER,
        action VARCHAR NOT NULL,
        description TEXT,
        ip_address VARCHAR,
        created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
    );
    """
    
    with engine.connect() as conn:
        conn.execute(text(sql))
        conn.commit()
    print("Activity Logs table created (if not exists).")

if __name__ == "__main__":
    force_create()
