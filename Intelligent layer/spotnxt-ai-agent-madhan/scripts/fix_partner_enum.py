import sys
import os
from sqlalchemy import create_engine, text

sys.path.append(os.getcwd())
from config import settings

def fix_enum():
    print("Fixing partnerstatus Enum...")
    database_url = settings.SYNC_DATABASE_URL
    engine = create_engine(database_url)
    
    with engine.connect() as conn:
        # 1. Create Type if not exists
        try:
            conn.execute(text("CREATE TYPE partnerstatus AS ENUM ('active', 'inactive', 'pending');"))
            conn.commit()
            print("✅ Type 'partnerstatus' created.")
        except Exception as e:
            print(f"ℹ️ Type creation msg (probably exists): {e}")
            conn.rollback()
            
        # 2. Alter Column to use Type
        try:
            # We need to drop default first if it conflicts as string
            conn.execute(text("ALTER TABLE partners ALTER COLUMN status DROP DEFAULT;"))
            
            # Cast column
            conn.execute(text("ALTER TABLE partners ALTER COLUMN status TYPE partnerstatus USING status::partnerstatus;"))
            
            # Restore default (optional, handled by app)
            # conn.execute(text("ALTER TABLE partners ALTER COLUMN status SET DEFAULT 'pending'::partnerstatus;"))
            
            conn.commit()
            print("✅ Column 'status' converted to 'partnerstatus'.")
        except Exception as e:
            print(f"❌ Column alteration failed: {e}")
            conn.rollback()

if __name__ == "__main__":
    fix_enum()
