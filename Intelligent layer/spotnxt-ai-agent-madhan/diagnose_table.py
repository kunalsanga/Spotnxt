from sqlalchemy import text
from db.session import SessionLocal

def check_pixel_id():
    db = SessionLocal()
    try:
        # Check if the column exists by selecting it
        result = db.execute(text("SELECT column_name FROM information_schema.columns WHERE table_name='meta_ad_accounts' AND column_name='pixel_id';"))
        rows = result.fetchall()
        if len(rows) > 0:
            print("pixel_id EXIST in meta_ad_accounts table.")
        else:
            print("pixel_id DOES NOT EXIST in meta_ad_accounts table.")

        # Test selecting the column anyway
        try:
            db.execute(text("SELECT pixel_id FROM meta_ad_accounts LIMIT 1;"))
            print("Test SELECT successful.")
        except Exception as e:
            print(f"Test SELECT failed: {e}")
            
    except Exception as e:
        print(f"Error checking schema: {e}")
    finally:
        db.close()

if __name__ == "__main__":
    check_pixel_id()
