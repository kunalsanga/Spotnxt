import asyncio
from db.session import SessionLocal
from sqlalchemy import text
from services.meta.meta_api import MetaAdsService
import json
import httpx

async def check_adset():
    with SessionLocal() as session:
        result = session.execute(
            text("SELECT * FROM meta_ad_accounts WHERE fb_account_id = 'act_1606114613341926'")
        )
        row = result.fetchone()
        if not row:
            print("No ad account found.")
            return
            
        col_names = result.keys()
        row_dict = dict(zip(col_names, row))
        token = row_dict.get('access_token') or row_dict.get('meta_access_token') or row_dict.get('page_access_token')
        
        meta = MetaAdsService()
        
        campaign_id = "120252650629000699"
        
        url = f"https://graph.facebook.com/v19.0/{campaign_id}/adsets"
        params = {
            "access_token": token,
            "fields": "id,name,targeting"
        }
        
        async with httpx.AsyncClient() as client:
            resp = await client.get(url, params=params)
            print("AdSets:", json.dumps(resp.json(), indent=2))
            
        # Test search
        query = "Higher education"
        res = await meta.search_interest(ad_account_id="act_1606114613341926", access_token=token, query=query)
        print("Search Interest Result:", res)

if __name__ == "__main__":
    asyncio.run(check_adset())
