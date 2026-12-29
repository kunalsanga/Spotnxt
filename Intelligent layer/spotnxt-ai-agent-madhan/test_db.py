import asyncio
from db.session import AsyncSessionLocal
from sqlalchemy import text

async def check():
    async with AsyncSessionLocal() as s:
        res = await s.execute(text("SELECT ad_account_id FROM meta_campaigns WHERE fb_campaign_id='120249219149500642'"))
        row = res.fetchone()
        if row:
            account_id = row[0]
            print("Account ID in DB for campaign:", account_id)
            
            res2 = await s.execute(text(f"SELECT fb_account_id FROM meta_ad_accounts WHERE id={account_id}"))
            row2 = res2.fetchone()
            print("FB Account ID:", row2[0] if row2 else "None")

if __name__ == "__main__":
    asyncio.run(check())
