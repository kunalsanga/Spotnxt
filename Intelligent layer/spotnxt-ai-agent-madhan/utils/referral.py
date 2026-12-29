# utils/referral.py
import uuid
from sqlalchemy.orm import Session
from models.user import User

def generate_referral_code(db: Session) -> str:
    while True:
        code = str(uuid.uuid4())[:8].upper()
        if not db.query(User).filter(User.referral_code == code).first():
            return code
