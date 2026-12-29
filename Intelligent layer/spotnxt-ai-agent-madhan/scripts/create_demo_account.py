import sys
import os

# Add the project root to sys.path so we can import from app
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy.orm import Session
from db.session import SessionLocal
from models.user import User
from models.meta.ad_accounts import MetaOAuthAccount, MetaAdAccount

def create_demo_account(user_email: str):
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == user_email).first()
        if not user:
            print(f"Error: User with email '{user_email}' not found.")
            return

        # 1. Create a dummy MetaOAuthAccount for Demo
        oauth = db.query(MetaOAuthAccount).filter(MetaOAuthAccount.user_id == user.id, MetaOAuthAccount.access_token == "DEMO_MODE_TOKEN").first()
        if not oauth:
            oauth = MetaOAuthAccount(
                user_id=user.id,
                fb_user_id="demo_fb_user_123",
                access_token="DEMO_MODE_TOKEN"
            )
            db.add(oauth)
            db.flush() # get ID
            
        # 2. Create a dummy MetaAdAccount linked to it
        ad_account = db.query(MetaAdAccount).filter(MetaAdAccount.user_id == user.id, MetaAdAccount.fb_account_id == "act_demo_123456").first()
        if not ad_account:
            ad_account = MetaAdAccount(
                user_id=user.id,
                fb_account_id="act_demo_123456",
                name="Demo Ad Account (Spotnxt)",
                currency="USD",
                timezone="America/Los_Angeles",
                access_token="DEMO_MODE_TOKEN",
                meta_oauth_account_id=oauth.id
            )
            db.add(ad_account)
        
        db.commit()
        print(f"Successfully activated Demo Mode for '{user.email}'!")
        print("They can now use the 'Demo Ad Account (Spotnxt)' in their dashboard.")
        
    except Exception as e:
        db.rollback()
        print(f"An error occurred: {e}")
    finally:
        db.close()

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python create_demo_account.py <user_email>")
        sys.exit(1)
    
    email = sys.argv[1]
    create_demo_account(email)
