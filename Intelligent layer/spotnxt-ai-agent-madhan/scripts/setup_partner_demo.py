import sys
import os

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy.orm import Session
from sqlalchemy import text
from db.session import engine, SessionLocal
from models.user import User
from models.partner import Partner
from models.meta.ad_accounts import MetaOAuthAccount, MetaAdAccount

def setup_global_demo(partner_email: str = None):
    db = SessionLocal()
    try:
        # 1. Add column to partners table if it doesn't exist
        try:
            db.execute(text("ALTER TABLE partners ADD COLUMN IF NOT EXISTS demo_user_id INTEGER REFERENCES users(id)"))
            db.commit()
            print("✅ Added 'demo_user_id' column to partners table")
        except Exception as e:
            db.rollback()
            print(f"Column might already exist: {e}")

        # 2. Create the Global Demo User
        demo_email = "demo_client@spotnxt.com"
        demo_user = db.query(User).filter(User.email == demo_email).first()
        if not demo_user:
            demo_user = User(
                email=demo_email,
                full_name="Global Demo Client",
                is_verified=True,
                is_active=True,
                workspace_name="Demo Workspace"
            )
            db.add(demo_user)
            db.flush()
            print(f"✅ Created Global Demo User: {demo_email}")
        else:
            print(f"ℹ️ Global Demo User already exists: {demo_email}")

        # 3. Create Dummy Meta Accounts for Demo User
        oauth = db.query(MetaOAuthAccount).filter(MetaOAuthAccount.user_id == demo_user.id).first()
        if not oauth:
            oauth = MetaOAuthAccount(
                user_id=demo_user.id,
                fb_user_id="demo_fb_user_123",
                access_token="DEMO_MODE_TOKEN"
            )
            db.add(oauth)
            db.flush()
            
        ad_account = db.query(MetaAdAccount).filter(MetaAdAccount.user_id == demo_user.id).first()
        if not ad_account:
            ad_account = MetaAdAccount(
                user_id=demo_user.id,
                fb_account_id="act_demo_123456",
                name="Demo Ad Account (Spotnxt)",
                currency="USD",
                timezone="America/Los_Angeles",
                access_token="DEMO_MODE_TOKEN",
                meta_oauth_account_id=oauth.id
            )
            db.add(ad_account)
            print("✅ Attached Meta Ad Account to Demo User")

        # 4. Map Demo User to Partner
        if partner_email:
            partner = db.query(Partner).filter(Partner.email == partner_email).first()
            if partner:
                partner.demo_user_id = demo_user.id
                print(f"✅ Mapped Global Demo User to Partner '{partner_email}'")
            else:
                print(f"❌ Partner '{partner_email}' not found in DB.")
        else:
            # Map to all active partners
            partners = db.query(Partner).all()
            for p in partners:
                p.demo_user_id = demo_user.id
            print(f"✅ Mapped Global Demo User to ALL {len(partners)} partners.")

        db.commit()
        print("\n🎉 Global Demo Sandbox is fully set up!")
        
    except Exception as e:
        db.rollback()
        print(f"An error occurred: {e}")
    finally:
        db.close()

if __name__ == "__main__":
    email = sys.argv[1] if len(sys.argv) > 1 else None
    setup_global_demo(email)
