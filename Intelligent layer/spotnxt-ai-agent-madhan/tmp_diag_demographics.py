"""
Diagnostic script to trace the complete demographic data pipeline.
Run: python tmp_diag_demographics.py
"""
import asyncio
import sys
import os
import logging

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger(__name__)

sys.path.insert(0, os.getcwd())

from db.session import AsyncSessionLocal
from models.meta.audience_demographics import AudienceDemographics
from models.meta.campaign import MetaCampaign
from models.meta.ad_set import MetaAdSet
from models.meta.ads import MetaAd
from models.meta.ad_accounts import MetaAdAccount
from sqlalchemy import select, func

async def diagnose():
    async with AsyncSessionLocal() as db:
        # 1. Check what accounts exist
        accounts = (await db.execute(select(MetaAdAccount).limit(5))).scalars().all()
        print(f"\n=== AD ACCOUNTS ({len(accounts)}) ===")
        for acc in accounts:
            print(f"  ID={acc.id}, FB={acc.fb_account_id}, User={acc.user_id}")

        # 2. Check campaigns with their FB IDs
        campaigns = (await db.execute(select(MetaCampaign).limit(20))).scalars().all()
        print(f"\n=== CAMPAIGNS ({len(campaigns)}) ===")
        fb_campaign_ids = []
        for c in campaigns:
            print(f"  ID={c.id}, FB_ID={c.fb_campaign_id}, Name={c.name[:50]}")
            if c.fb_campaign_id:
                fb_campaign_ids.append(c.fb_campaign_id)

        # 3. Check ad sets
        adsets = (await db.execute(select(MetaAdSet).limit(20))).scalars().all()
        print(f"\n=== AD SETS ({len(adsets)}) ===")
        fb_adset_ids = []
        for s in adsets:
            print(f"  ID={s.id}, FB_ID={s.fb_ad_set_id}, Name={s.name[:40]}")
            if s.fb_ad_set_id:
                fb_adset_ids.append(s.fb_ad_set_id)

        # 4. Check ads
        ads = (await db.execute(select(MetaAd).limit(20))).scalars().all()
        print(f"\n=== ADS ({len(ads)}) ===")
        fb_ad_ids = []
        for a in ads:
            print(f"  ID={a.id}, FB_ID={a.fb_ad_id}")
            if a.fb_ad_id:
                fb_ad_ids.append(a.fb_ad_id)

        # 5. Check audience_demographics table
        total = (await db.execute(select(func.count()).select_from(AudienceDemographics))).scalar()
        print(f"\n=== AUDIENCE_DEMOGRAPHICS TABLE ===")
        print(f"  Total rows: {total}")

        if total > 0:
            sample = (await db.execute(select(AudienceDemographics).limit(10))).scalars().all()
            print(f"  Sample rows:")
            for r in sample:
                print(f"    level={r.level}, campaign_id={r.campaign_id}, adset_id={r.adset_id}, "
                      f"breakdownType={r.breakdown_type}, breakdownValue={r.breakdown_value}, "
                      f"spend={r.spend}")

            # Check ID match
            print(f"\n  Checking ID format match:")
            print(f"    Campaign IDs in campaigns table: {fb_campaign_ids[:3]}")
            demo_camp_ids = (await db.execute(
                select(AudienceDemographics.campaign_id).distinct().limit(5)
            )).scalars().all()
            print(f"    Campaign IDs in demographics table: {[r for r in demo_camp_ids if r][:5]}")
        else:
            print("  ⚠️  Table is EMPTY — no demographic data has been saved to DB yet!")
            print(f"  This means fetch_audience_demographics in meta_api.py returned no data,")
            print(f"  OR upsert_audience_demographics was never called.")


if __name__ == "__main__":
    asyncio.run(diagnose())
