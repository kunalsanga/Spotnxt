from sqlalchemy import text
from db.session import SessionLocal
from models.user import User

def make_premium():
    with SessionLocal() as session:
        result = session.execute(
            text("SELECT id, email, is_premium, subscription_active FROM users WHERE email = 'landmarketmarketing@gmail.com'")
        )
        user = result.fetchone()
        print("Before update:", user)
        
        session.execute(
            text("UPDATE users SET is_premium = True, subscription_active = True WHERE email = 'landmarketmarketing@gmail.com'")
        )
        session.commit()
        
        result2 = session.execute(
            text("SELECT id, email, is_premium, subscription_active FROM users WHERE email = 'landmarketmarketing@gmail.com'")
        )
        user2 = result2.fetchone()
        print("After update:", user2)

if __name__ == "__main__":
    make_premium()
