import asyncio
from db.session import SessionLocal
from sqlalchemy import text
from services.meta.meta_api import MetaAdsService
import json
import httpx

async def check_adset():
    with SessionLocal() as session:
        result = session.execute(
            text("SELECT access_token FROM meta_ad_accounts WHERE fb_account_id = 'act_1606114613341926'")
        )
        row = result.fetchone()
        token = row[0]
        
        url = f"https://graph.facebook.com/v22.0/act_1606114613341926/targetingsearch"
        params = {
            "type": "adinterest",
            "q": "Higher education",
            "limit": 10,
            "access_token": token
        }
        
        async with httpx.AsyncClient() as client:
            resp = await client.get(url, params=params)
            print("Search Data:", json.dumps(resp.json(), indent=2))

if __name__ == "__main__":
    asyncio.run(check_adset())
