import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import asyncio
from db.session import AsyncSessionLocal
from sqlalchemy import select
from models.user import User

async def check_users():
    print("Checking users in Supabase PostgreSQL DB...")
    async with AsyncSessionLocal() as session:
        result = await session.execute(select(User).limit(5))
        users = result.scalars().all()
        print(f"Found {len(users)} users in DB:")
        for u in users:
            print(f"  User ID: {u.id}, Email: {u.email}")
            
        if not users:
            print("Creating default dev user (ID: 1, email: dev@spotnxt.com)...")
            dev_user = User(id=1, email="dev@spotnxt.com", is_active=True, is_verified=True, is_trial=True)
            session.add(dev_user)
            await session.commit()
            print("Dev user created successfully!")

if __name__ == "__main__":
    asyncio.run(check_users())
