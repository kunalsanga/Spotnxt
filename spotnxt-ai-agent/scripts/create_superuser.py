import sys
import os
import argparse
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Add project root to path
sys.path.append(os.getcwd())

from db.session import get_db
from models.admin import AdminUser, AdminRole
from utils.security import get_password_hash
from db.base import Base
from config import settings

# Setup DB connection (Synchronous for script)
# Assuming settings.SYNC_DATABASE_URL exists or we use the async URL with string replace?
# Let's check config.py usually. But for now, using the one from db/session or creating new.
# db.session imports async_engine. We need sync engine for simple script or run async.
# easiest is to use a sync engine if we have the URL.

def create_superuser(email, password, name):
    # Create sync engine
    database_url = settings.SYNC_DATABASE_URL
    if not database_url:
        print("Error: SYNC_DATABASE_URL not found in settings.")
        return

    engine = create_engine(database_url)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = SessionLocal()
    
    try:
        # Create tables if not exist (optional but good for genesis)
        Base.metadata.create_all(bind=engine) 
        
        existing = db.query(AdminUser).filter(AdminUser.email == email).first()
        if existing:
            print(f"Admin with email {email} already exists.")
            return

        new_admin = AdminUser(
            email=email,
            hashed_password=get_password_hash(password),
            full_name=name,
            role=AdminRole.SUPER_ADMIN,
            is_active=True
        )
        db.add(new_admin)
        db.commit()
        print(f"Successfully created Super Admin: {email}")
        
    except Exception as e:
        print(f"Error creating admin: {e}")
        db.rollback()
    finally:
        db.close()

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Create a Super Admin user.")
    parser.add_argument("--email", required=True, help="Admin email")
    parser.add_argument("--password", required=True, help="Admin password")
    parser.add_argument("--name", default="Super Admin", help="Admin Name")
    
    args = parser.parse_args()
    
    create_superuser(args.email, args.password, args.name)