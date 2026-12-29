import asyncio
from db import AsyncSessionLocal
from sqlalchemy import select, or_
from models import CompetitorAdStaging, BrandIntelligence
from brand_config import get_brand_db_keys

async def audit():
    companies = ["CASHe", "Lendingkart", "LoanTap", "Navi", "playschools"]
    
    total_staging_rows = 0
    total_active_all = 0
    total_inactive_all = 0
    
    results = []

    async with AsyncSessionLocal() as db:
        for company in companies:
            db_keys = get_brand_db_keys(company)
            
            # Staging
            key_conds = [CompetitorAdStaging.competitor_id.ilike(k) for k in db_keys]
            stmt_staging = select(CompetitorAdStaging).where(or_(*key_conds))
            res = await db.execute(stmt_staging)
            ads = res.scalars().all()
            
            total_ads = len(ads)
            active_ads = sum(1 for ad in ads if ad.is_active)
            inactive_ads = total_ads - active_ads
            
            total_staging_rows += total_ads
            total_active_all += active_ads
            total_inactive_all += inactive_ads
            
            # Brand Intelligence
            stmt_intel = select(BrandIntelligence).where(BrandIntelligence.brand.ilike(company))
            res_intel = await db.execute(stmt_intel)
            intel_row = res_intel.scalar_one_or_none()
            
            intel_exists = "Yes" if intel_row else "No"
            rollup_active = intel_row.active_ads if intel_row else "N/A"
            
            # Aliases
            alias_found = "Yes" if len(db_keys) > 1 else "No"
            
            # Status Logic
            if total_ads == 0:
                status = "A (Genuinely no ads)"
            elif active_ads == 0 and inactive_ads > 0:
                status = "B (Has ads but all inactive)"
            elif total_ads > 0 and len(db_keys) > 1:
                status = "C (Ads under alias)"
            else:
                status = "E (Data inconsistency / Check further)"
                
            if intel_row and intel_row.total_collected_ads != total_ads:
                status = "D (Rollup/Refresh problem)"
                
            if total_ads > 0 and intel_row and intel_row.total_collected_ads == total_ads and active_ads > 0:
                status = "OK"

            results.append({
                "company": company,
                "staging_total": total_ads,
                "active": active_ads,
                "inactive": inactive_ads,
                "intel_exists": intel_exists,
                "rollup_active": rollup_active,
                "alias_found": alias_found,
                "status": status,
                "db_keys": db_keys,
                "ads": ads
            })
            
            print(f"--- {company} ---")
            print(f"DB Keys searched: {db_keys}")
            print(f"Staging Total: {total_ads} (Active: {active_ads}, Inactive: {inactive_ads})")
            if intel_row:
                print(f"BrandIntelligence: Exists (Collected: {intel_row.total_collected_ads}, Active: {intel_row.active_ads})")
            else:
                print("BrandIntelligence: None")
            if ads:
                print("Ads:")
                for ad in ads:
                    print(f"  - ID: {ad.ad_id} | is_active: {ad.is_active} | end_date: {ad.end_date} | competitor_id: {ad.competitor_id}")
            print("\n")

    print(f"Total rows in staging for these 5 companies: {total_staging_rows}")
    print(f"Total active ads: {total_active_all}")
    print(f"Total inactive ads: {total_inactive_all}\n")
    
    print("| Company | Staging Total | Active | Inactive | Brand Intelligence Exists | Rollup Active | Alias Found | Status |")
    print("|---------|---------------|--------|----------|---------------------------|---------------|-------------|--------|")
    for r in results:
        print(f"| {r['company']} | {r['staging_total']} | {r['active']} | {r['inactive']} | {r['intel_exists']} | {r['rollup_active']} | {r['alias_found']} | {r['status']} |")

if __name__ == "__main__":
    import sys
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(audit())
