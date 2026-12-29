# scripts/seed_dummy_metrics.py
"""
Seeds dummy campaign metrics data for testing purposes.
Run with: python -m scripts.seed_dummy_metrics
"""

import asyncio
import random
from datetime import date, timedelta
from decimal import Decimal
import sys
import os

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import select
from db.session import AsyncSessionLocal
from models.meta.campaign import MetaCampaign, CampaignDailySummary, CampaignBreakdownInsights


async def seed_dummy_metrics():
    """
    Seeds realistic dummy metrics for all campaigns in the database.
    """
    async with AsyncSessionLocal() as db:
        # Get all campaigns
        result = await db.execute(select(MetaCampaign))
        campaigns = result.scalars().all()
        
        if not campaigns:
            print("❌ No campaigns found in database. Please create campaigns first.")
            return
        
        print(f"📊 Found {len(campaigns)} campaign(s). Seeding metrics...")
        
        for campaign in campaigns:
            print(f"\n🎯 Processing: {campaign.name} (ID: {campaign.id})")
            
            # Check if metrics already exist
            existing = await db.execute(
                select(CampaignDailySummary)
                .where(CampaignDailySummary.campaign_id == campaign.id)
                .limit(1)
            )
            if existing.scalar():
                print(f"   ⏭️  Metrics already exist, skipping...")
                continue
            
            # Generate 30 days of daily metrics
            today = date.today()
            for days_ago in range(30, 0, -1):
                metric_date = today - timedelta(days=days_ago)
                
                # Generate realistic random metrics
                impressions = random.randint(5000, 50000)
                clicks = random.randint(100, int(impressions * 0.05))  # 1-5% CTR
                reach = random.randint(int(impressions * 0.6), impressions)
                conversions = random.randint(5, int(clicks * 0.15))  # 5-15% conversion rate
                spend = Decimal(str(random.uniform(500, 5000))).quantize(Decimal("0.01"))
                revenue = Decimal(str(float(spend) * random.uniform(1.5, 4.0))).quantize(Decimal("0.01"))
                
                # Calculate derived metrics
                ctr = (clicks / impressions * 100) if impressions > 0 else 0
                cpc = (spend / clicks) if clicks > 0 else Decimal("0")
                cpm = (spend / impressions * 1000) if impressions > 0 else Decimal("0")
                cpa = (spend / conversions) if conversions > 0 else Decimal("0")
                roas = float(revenue / spend) if spend > 0 else 0
                frequency = impressions / reach if reach > 0 else 0
                
                daily_summary = CampaignDailySummary(
                    campaign_id=campaign.id,
                    date=metric_date,
                    spend=spend,
                    impressions=impressions,
                    clicks=clicks,
                    reach=reach,
                    conversions=conversions,
                    revenue=revenue,
                    ctr=round(ctr, 2),
                    cpc=cpc.quantize(Decimal("0.01")),
                    cpm=cpm.quantize(Decimal("0.01")),
                    cpa=cpa.quantize(Decimal("0.01")),
                    roas=round(roas, 2),
                    frequency=round(frequency, 2)
                )
                db.add(daily_summary)
            
            print(f"   ✅ Added 30 days of metrics")
            
            # Also add breakdown insights (by age, gender, platform)
            await seed_breakdown_insights(db, campaign.id)
        
        await db.commit()
        print("\n🎉 Successfully seeded all dummy metrics!")


async def seed_breakdown_insights(db, campaign_id: int):
    """
    Seeds breakdown insights for age, gender, and platform dimensions.
    """
    today = date.today()
    
    # Age breakdowns
    age_groups = ["18-24", "25-34", "35-44", "45-54", "55-64", "65+"]
    # Gender breakdowns  
    genders = ["male", "female"]
    # Platform breakdowns
    platforms = ["facebook", "instagram", "messenger", "audience_network"]
    
    breakdowns = [
        ("age", age_groups),
        ("gender", genders),
        ("publisher_platform", platforms)
    ]
    
    for days_ago in [7, 14, 21, 28]:  # Sample data for 4 dates
        metric_date = today - timedelta(days=days_ago)
        
        for breakdown_type, values in breakdowns:
            for value in values:
                impressions = random.randint(1000, 10000)
                clicks = random.randint(20, int(impressions * 0.04))
                spend = Decimal(str(random.uniform(100, 1000))).quantize(Decimal("0.01"))
                conversions = random.randint(1, int(clicks * 0.1))
                
                insight = CampaignBreakdownInsights(
                    campaign_id=campaign_id,
                    date=metric_date,
                    breakdown_type=breakdown_type,
                    breakdown_value=value,
                    spend=spend,
                    impressions=impressions,
                    clicks=clicks,
                    reach=random.randint(int(impressions * 0.7), impressions),
                    conversions=conversions,
                    revenue=Decimal(str(float(spend) * random.uniform(1.2, 3.0))).quantize(Decimal("0.01")),
                    ctr=round(clicks / impressions * 100, 2) if impressions > 0 else 0,
                    cpc=(spend / clicks).quantize(Decimal("0.01")) if clicks > 0 else Decimal("0"),
                    cpm=(spend / impressions * 1000).quantize(Decimal("0.01")) if impressions > 0 else Decimal("0"),
                    cpa=(spend / conversions).quantize(Decimal("0.01")) if conversions > 0 else Decimal("0"),
                    roas=round(float(spend) * random.uniform(1.5, 3.0) / float(spend), 2) if spend > 0 else 0,
                    frequency=round(random.uniform(1.2, 2.5), 2)
                )
                db.add(insight)
    
    print(f"   ✅ Added breakdown insights (age, gender, platform)")


if __name__ == "__main__":
    print("=" * 50)
    print("🌱 DUMMY METRICS SEEDER")
    print("=" * 50)
    asyncio.run(seed_dummy_metrics())
