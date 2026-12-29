import asyncio
import logging
import sys
import os

# Ensure the app root is in the Python path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from sqlalchemy import select
from db.session import AsyncSessionLocal
from models.meta.ad_accounts import MetaAdAccount
from services.meta.meta_api import MetaAdsService

# Suppress debug logs for cleaner output
logging.basicConfig(level=logging.WARNING)

async def test_pixel_fetch():
    print("--- Starting Pixel Fetch Test ---")
    async with AsyncSessionLocal() as db:
        # Get all ad accounts from the database
        result = await db.execute(select(MetaAdAccount))
        accounts = result.scalars().all()
        
        if not accounts:
            print("[X] No ad accounts found in the database.")
            return

        for account in accounts:
            print(f"\n[OK] Found Ad Account in DB: {account.fb_account_id}")
            if not account.access_token:
                print("[X] No access token available for this account.")
                continue

            fb_account_id = account.fb_account_id.replace("act_", "") if account.fb_account_id else ""
            meta_service = MetaAdsService()
            
            print(f"[*] Fetching pixels from Meta API for account: {fb_account_id}...")
            try:
                pixels = await meta_service.get_ad_account_pixels(fb_account_id, account.access_token)
                if not pixels:
                    print("[!] No pixels returned from Meta API. (The account might not have any pixels created)")
                else:
                    print(f"[*] Success! Found {len(pixels)} pixel(s):")
                    active_pixels = [p for p in pixels if not p.get('is_unavailable')]
                    chosen_pixel = active_pixels[0] if active_pixels else pixels[0]
                    
                    account.pixel_id = chosen_pixel.get("id")
                    await db.commit()
                    print(f"[SUCCESS] Saved Pixel ID {account.pixel_id} to the database for this account!")
                    
                    for p in pixels:
                        status = "Unavailable" if p.get('is_unavailable') else "Active"
                        is_saved = " (SAVED)" if p.get('id') == account.pixel_id else ""
                        print(f"  - ID: {p.get('id')} | Name: '{p.get('name')}' | Status: {status}{is_saved}")
            except Exception as e:
                print(f"[X] Error fetching pixels for {fb_account_id}: {e}")

if __name__ == "__main__":
    asyncio.run(test_pixel_fetch())
