"""Create super admin user"""
import sys
import os

# Perform the sys.path adjustment to allow importing from the parent directory
current_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.dirname(current_dir)
sys.path.insert(0, parent_dir)

from passlib.context import CryptContext
from sqlalchemy import create_engine, text
from config import settings
from models.admin import AdminRole

# Initialize password context
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

def create_super_admin():
    email = "admin@spotnxt.com"
    password = "admin123"
    
    # Hash the password
    hashed_password = pwd_context.hash(password)
    
    # Create database engine
    if not settings.SYNC_DATABASE_URL:
        print("Error: SYNC_DATABASE_URL not found in settings.")
        return

    engine = create_engine(settings.SYNC_DATABASE_URL)
    
    try:
        with engine.connect() as conn:
            # Check if user already exists
            result = conn.execute(
                text("SELECT id FROM admin_users WHERE email = :email"),
                {"email": email}
            )
            existing_user = result.fetchone()
            
            if existing_user:
                print(f"User with email {email} already exists. Updating password and role...")
                conn.execute(
                    text("""
                        UPDATE admin_users 
                        SET hashed_password = :password, 
                            role = :role, 
                            is_active = :is_active 
                        WHERE email = :email
                    """),
                    {
                        "password": hashed_password,
                        "role": AdminRole.SUPER_ADMIN.value,
                        "is_active": True,
                        "email": email
                    }
                )
                print("User updated successfully.")
            else:
                print(f"Creating new super admin user {email}...")
                conn.execute(
                    text("""
                        INSERT INTO admin_users (email, hashed_password, role, is_active, created_at, updated_at)
                        VALUES (:email, :password, :role, :is_active, TIMEZONE('Asia/Kolkata', now()), TIMEZONE('Asia/Kolkata', now()))
                    """),
                    {
                        "email": email,
                        "password": hashed_password,
                        "role": AdminRole.SUPER_ADMIN.value,
                        "is_active": True
                    }
                )
                print("User created successfully.")
            
            conn.commit()
            
            # Verify the user
            result = conn.execute(
                text("SELECT email, role, is_active FROM admin_users WHERE email = :email"),
                {"email": email}
            )
            user = result.fetchone()
            print("\nVerification:")
            print(f"Email: {user[0]}")
            print(f"Role: {user[1]}")
            print(f"Active: {user[2]}")
            
    except Exception as e:
        print(f"An error occurred: {e}")

if __name__ == "__main__":
    create_super_admin()
