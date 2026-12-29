# scripts/grant_credits.py

import sys
import os
ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

import argparse
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("SYNC_DATABASE_URL")

engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(bind=engine)

from models.user import User
from models.credits import CreditTransaction, CreditTransactionType  # ✅ IMPORT ENUM

def grant_credits(email: str, amount: int, desc: str):
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == email).first()
        if not user:
            raise Exception("User not found")

        # 1️⃣ Update balance
        user.credits += amount

        # 2️⃣ Create ledger entry (CORRECT)
        tx = CreditTransaction(
            user_id=user.id,
            amount=amount,
            transaction_type=CreditTransactionType.ADMIN_GRANT,  # ✅ FIX
            description=desc
        )

        db.add(tx)
        db.commit()

        print(f"✅ Granted {amount} credits to {email}")

    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--email", required=True)
    parser.add_argument("--amount", type=int, required=True)
    parser.add_argument("--desc", default="Admin grant")

    args = parser.parse_args()
    grant_credits(args.email, args.amount, args.desc)
