import asyncio
import os
import json
from dotenv import load_dotenv
from services.meta.meta_api import MetaAdsService
from db.session import AsyncSessionLocal
from models.meta.ad_accounts import MetaAdAccount
from sqlalchemy import select

load_dotenv()

async def test_meta():
    async with AsyncSessionLocal() as db:
        acc = await db.scalar(select(MetaAdAccount).where(MetaAdAccount.fb_account_id == 'act_891444314033867'))
        if not acc:
            print("Account not found")
            return
        token = acc.access_token
        
    svc = MetaAdsService()
    try:
        # Check insights
        endpoint = f"120249219149500642/insights"
        params = {
            "date_preset": "maximum",
            "fields": "cpc,cpm,ctr,spend,impressions,clicks,actions,cost_per_action_type,reach,frequency,date_start,date_stop",
            "level": "campaign",
            "time_increment": 1
        }
        res = await svc._robust_request("GET", endpoint, token, params=params)
        print("Maximum Insights:", json.dumps(res.get("data", []), indent=2))

        params["date_preset"] = "last_90d"
        res = await svc._robust_request("GET", endpoint, token, params=params)
        print("Last 90d Insights:", json.dumps(res.get("data", []), indent=2))

    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    asyncio.run(test_meta())
