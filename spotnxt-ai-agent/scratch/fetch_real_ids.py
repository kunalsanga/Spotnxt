import asyncio
from db.session import SessionLocal
from sqlalchemy import text
from services.meta.meta_api import MetaAdsService
import json
import httpx

async def fetch_real_ids():
    with SessionLocal() as session:
        result = session.execute(
            text("SELECT access_token FROM meta_ad_accounts WHERE fb_account_id = 'act_1606114613341926'")
        )
        token = result.fetchone()[0]
        
        async with httpx.AsyncClient() as client:
            for q in ["Undergraduate degree", "University"]:
                url = f"https://graph.facebook.com/v22.0/act_1606114613341926/targetingsearch"
                params = {
                    "type": "adinterest",
                    "q": q,
                    "limit": 10,
                    "access_token": token
                }
                resp = await client.get(url, params=params)
                data = resp.json().get("data", [])
                
                # Filter for valid interests
                valid = [d for d in data if d.get("type", "").lower() in ("interests", "adinterest")]
                
                if valid:
                    best = valid[0]
                    print(f"Query: {q} -> ID: {best['id']}, Name: {best['name']}")
                else:
                    print(f"Query: {q} -> Not found")

if __name__ == "__main__":
    asyncio.run(fetch_real_ids())
