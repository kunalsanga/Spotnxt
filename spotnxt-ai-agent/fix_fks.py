import os
import sys
from sqlalchemy import create_engine, text

# Add the project root to sys.path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from config import settings

def fix_foreign_keys():
    db_url = settings.SYNC_DATABASE_URL
    print(f"Connecting to database...")
    engine = create_engine(db_url)
    
    with engine.begin() as conn:
        print("Fixing FK for users.partner_id...")
        conn.execute(text("ALTER TABLE users DROP CONSTRAINT IF EXISTS fk_users_partner_id;"))
        conn.execute(text("ALTER TABLE users ADD CONSTRAINT fk_users_partner_id FOREIGN KEY (partner_id) REFERENCES partners(id) ON DELETE SET NULL;"))

        print("Fixing FK for partner_commissions.user_id...")
        conn.execute(text("ALTER TABLE partner_commissions ALTER COLUMN user_id DROP NOT NULL;"))
        conn.execute(text("ALTER TABLE partner_commissions DROP CONSTRAINT IF EXISTS partner_commissions_user_id_fkey;"))
        conn.execute(text("ALTER TABLE partner_commissions ADD CONSTRAINT partner_commissions_user_id_fkey FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE SET NULL;"))

        print("Fixing FK for partner_commissions.partner_id...")
        conn.execute(text("ALTER TABLE partner_commissions ALTER COLUMN partner_id DROP NOT NULL;"))
        conn.execute(text("ALTER TABLE partner_commissions DROP CONSTRAINT IF EXISTS partner_commissions_partner_id_fkey;"))
        conn.execute(text("ALTER TABLE partner_commissions ADD CONSTRAINT partner_commissions_partner_id_fkey FOREIGN KEY (partner_id) REFERENCES partners(id) ON DELETE CASCADE;"))

        print("Fixing FK for partner_payouts.partner_id...")
        conn.execute(text("ALTER TABLE partner_payouts ALTER COLUMN partner_id DROP NOT NULL;"))
        conn.execute(text("ALTER TABLE partner_payouts DROP CONSTRAINT IF EXISTS partner_payouts_partner_id_fkey;"))
        conn.execute(text("ALTER TABLE partner_payouts ADD CONSTRAINT partner_payouts_partner_id_fkey FOREIGN KEY (partner_id) REFERENCES partners(id) ON DELETE CASCADE;"))

    print("Foreign key constraints updated successfully.")

if __name__ == "__main__":
    fix_foreign_keys()
