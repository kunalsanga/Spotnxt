import asyncio
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy import text
import os
from dotenv import load_dotenv

load_dotenv()

async def main():
    db_url = os.environ.get("ASYNC_DATABASE_URL")
    if not db_url:
        print("No ASYNC_DATABASE_URL")
        return
        
    engine = create_async_engine(db_url)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    
    async with async_session() as session:
        # Get plans
        result = await session.execute(text("SELECT id, name, tier FROM subscription_plans WHERE tier = 'ENTERPRISE'"))
        plans = result.fetchall()
        print(f"Enterprise Plans: {plans}")
        
        if not plans:
            print("No enterprise plan found, creating one...")
            await session.execute(text("INSERT INTO subscription_plans (id, name, tier, price, currency, type) VALUES ('ent_1', 'Enterprise Plan', 'ENTERPRISE', 1000, 'INR', 'monthly') ON CONFLICT DO NOTHING"))
            await session.commit()
            plan_id = 'ent_1'
        else:
            plan_id = plans[0][0]
            
        print(f"Using plan_id: {plan_id}")
        
        # Update user 50
        await session.execute(text(f"UPDATE users SET subscription_plan_id = '{plan_id}', subscription_active = true WHERE id = 50"))
        await session.commit()
        
        # Verify user
        result = await session.execute(text("SELECT id, email, subscription_plan_id, subscription_active FROM users WHERE id = 50"))
        user = result.fetchone()
        print(f"Updated User: {user}")

asyncio.run(main())
