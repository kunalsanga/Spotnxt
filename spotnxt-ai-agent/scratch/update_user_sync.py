from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy import text
import os
from dotenv import load_dotenv

load_dotenv()

def main():
    db_url = os.environ.get("SYNC_DATABASE_URL")
    if not db_url:
        print("No SYNC_DATABASE_URL")
        return
        
    engine = create_engine(db_url)
    Session = sessionmaker(engine)
    
    with Session() as session:
        # Get plans
        result = session.execute(text("SELECT id, name, tier FROM subscription_plans WHERE tier = 'ENTERPRISE'"))
        plans = result.fetchall()
        print(f"Enterprise Plans: {plans}")
        
        if not plans:
            print("No enterprise plan found, creating one...")
            session.execute(text("INSERT INTO subscription_plans (id, name, tier, price, currency) VALUES ('ent_1', 'Enterprise Plan', 'ENTERPRISE', 1000, 'INR') ON CONFLICT DO NOTHING"))
            session.commit()
            plan_id = 'ent_1'
        else:
            plan_id = plans[0][0]
            
        print(f"Using plan_id: {plan_id}")
        
        # Update user 50
        session.execute(text(f"UPDATE users SET subscription_plan_id = '{plan_id}', subscription_active = true WHERE id = 50"))
        session.commit()
        
        # Verify user
        result = session.execute(text("SELECT id, email, subscription_plan_id, subscription_active FROM users WHERE id = 50"))
        user = result.fetchone()
        print(f"Updated User: {user}")

if __name__ == "__main__":
    main()
