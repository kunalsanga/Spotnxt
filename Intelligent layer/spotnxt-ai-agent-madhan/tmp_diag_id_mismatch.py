"""
Diagnostic: show exactly what IDs are passed to fetch_demographics_node
and whether they match anything in the audience_demographics table.
Run: venv\Scripts\python.exe tmp_diag_id_mismatch.py
"""
import asyncio
import sys, os
sys.path.insert(0, os.getcwd())

from db.session import AsyncSessionLocal
from sqlalchemy import text

async def check():
    async with AsyncSessionLocal() as db:
        # Show all distinct campaign_ids in audience_demographics
        res = await db.execute(text(
            "SELECT DISTINCT campaign_id FROM audience_demographics WHERE campaign_id IS NOT NULL LIMIT 20"
        ))
        demo_ids = [r[0] for r in res.fetchall()]
        print(f"\n[1] Campaign IDs stored in audience_demographics ({len(demo_ids)}):")
        for i in demo_ids:
            print(f"    {i!r}")

        # Show all fb_campaign_ids from meta_campaigns  
        res2 = await db.execute(text(
            "SELECT fb_campaign_id, name FROM meta_campaigns LIMIT 20"
        ))
        camp_rows = res2.fetchall()
        print(f"\n[2] fb_campaign_id in meta_campaigns ({len(camp_rows)}):")
        for r in camp_rows:
            print(f"    {r[0]!r}  ({r[1][:40]})")

        # Check if any overlap
        camp_ids = [r[0] for r in camp_rows]
        overlap = set(demo_ids) & set(camp_ids)
        print(f"\n[3] Overlap between the two sets: {overlap or 'NONE — IDs do not match!'}")

        # Check what audience_demographics adset_ids look like
        res3 = await db.execute(text(
            "SELECT DISTINCT adset_id FROM audience_demographics WHERE adset_id IS NOT NULL LIMIT 5"
        ))
        demo_adset_ids = [r[0] for r in res3.fetchall()]
        print(f"\n[4] Adset IDs in audience_demographics: {demo_adset_ids}")

        res4 = await db.execute(text(
            "SELECT fb_ad_set_id FROM meta_ad_sets LIMIT 5"
        ))
        adset_rows = [r[0] for r in res4.fetchall()]
        print(f"[5] fb_ad_set_id in meta_ad_sets: {adset_rows}")

        overlap2 = set(demo_adset_ids) & set(adset_rows)
        print(f"[6] Adset ID overlap: {overlap2 or 'NONE'}")

if __name__ == "__main__":
    asyncio.run(check())
