import asyncio
from services.meta.meta_api import MetaAdsService
from services.meta.campaign_publisher import _resolve_interests
import logging

logging.basicConfig(level=logging.INFO)

async def test_resolve():
    meta = MetaAdsService()
    # Ad account and token are not easily available unless I fetch them from the db or user.
    # Wait, the MetaAdsService fetches the system token if access_token is None?
    # No, it needs access_token and ad_account_id.
    
    # Let me just check the uvicorn stdout by redirecting it? No, uvicorn was started in another session.
    pass

if __name__ == "__main__":
    asyncio.run(test_resolve())
