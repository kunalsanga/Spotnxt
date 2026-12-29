"""List all tables in the database."""
import sys
sys.path.insert(0, '.')

from db.session import engine
from sqlalchemy import text

with engine.connect() as conn:
    result = conn.execute(text("""
        SELECT table_name 
        FROM information_schema.tables 
        WHERE table_schema = 'public' 
        ORDER BY table_name
    """))
    tables = [row[0] for row in result]
    print(f"Total tables: {len(tables)}")
    print("-" * 40)
    for t in tables:
        print(f"  {t}")
