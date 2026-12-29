import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import time
from db.session import SessionLocal
from models.user import User

def test_sync_db():
    print("Testing SessionLocal sync connection to Supabase DB...")
    start = time.time()
    try:
        db = SessionLocal()
        user = db.query(User).filter(User.id == 1).first()
        print(f"SUCCESS: SYNC DB CONNECTED in {time.time() - start:.2f}s! User email: {user.email if user else None}")
        db.close()
    except Exception as e:
        print(f"FAILED: SYNC DB CONNECTION in {time.time() - start:.2f}s: {e}")

if __name__ == "__main__":
    test_sync_db()
