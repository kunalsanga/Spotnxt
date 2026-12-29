"""Reset admin password to admin123"""
import sys
sys.path.insert(0, '.')
from passlib.context import CryptContext
from sqlalchemy import create_engine, text
from config import settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
new_hash = pwd_context.hash("admin123")

engine = create_engine(settings.SYNC_DATABASE_URL)
with engine.connect() as conn:
    conn.execute(text("UPDATE admin_users SET hashed_password = :hash WHERE email = 'admin@spotnxt.com'"), {"hash": new_hash})
    conn.commit()
    print("Password reset successfully!")
    print("Email: admin@spotnxt.com")
    print("Password: admin123")
