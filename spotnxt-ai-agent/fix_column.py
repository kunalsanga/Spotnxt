from sqlalchemy import text
from db.session import SessionLocal

def fix_schema():
    db = SessionLocal()
    try:
        # Avoid running if the column already exists just in case
        result = db.execute(text("SELECT column_name FROM information_schema.columns WHERE table_name='meta_ad_accounts' AND column_name='pixel_id';"))
        rows = result.fetchall()
        if len(rows) > 0:
            print("pixel_id already exists!")
            return

        print("Adding pixel_id...")
        db.execute(text("ALTER TABLE meta_ad_accounts ADD COLUMN pixel_id VARCHAR(50);"))
        db.commit()
        print("Success! pixel_id added.")
        
    except Exception as e:
        db.rollback()
        print(f"Error checking/fixing schema: {e}")
    finally:
        db.close()

if __name__ == "__main__":
    fix_schema()
