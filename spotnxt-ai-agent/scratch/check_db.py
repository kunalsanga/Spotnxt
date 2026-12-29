import asyncio
import os
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy import text

DATABASE_URL = "postgresql+asyncpg://postgres.gqvucymqgvuwdfpdagcd:fiNtecHadmiN@aws-1-ap-south-1.pooler.supabase.com:6543/postgres?sslmode=require"

async def check_account():
    engine = create_async_engine(DATABASE_URL)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    
    async with async_session() as session:
        # Check table meta_ad_accounts or ad_accounts
        query = text("""
            SELECT column_name
            FROM information_schema.columns
            WHERE table_name = 'meta_ad_accounts' OR table_name = 'ad_accounts' OR table_name = 'meta_accounts';
        """)
        result = await session.execute(query)
        columns = [row[0] for row in result.fetchall()]
        print("Columns:", columns)
        
        # Let's guess the table name is `meta_ad_accounts`
        query = text("SELECT * FROM meta_ad_accounts WHERE account_id = 'act_891444314033867'")
        try:
            result = await session.execute(query)
            row = result.fetchone()
            if row:
                print("Row found:", dict(row._mapping))
            else:
                print("No row found.")
        except Exception as e:
            print("Error:", e)

if __name__ == "__main__":
    asyncio.run(check_account())
