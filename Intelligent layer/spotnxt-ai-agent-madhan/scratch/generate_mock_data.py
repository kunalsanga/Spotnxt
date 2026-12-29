import os
import json
import uuid
import random
from datetime import date, timedelta, datetime
from decimal import Decimal

# Ensure directories exist
BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
MOCK_DIR = os.path.join(BASE_DIR, 'mock_data')
META_DIR = os.path.join(MOCK_DIR, 'meta')
GOOGLE_DIR = os.path.join(MOCK_DIR, 'google')

os.makedirs(META_DIR, exist_ok=True)
os.makedirs(GOOGLE_DIR, exist_ok=True)

# Helper function to serialize Decimal and Dates
class CustomJSONEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, Decimal):
            return float(obj)
        if isinstance(obj, (date, datetime)):
            return obj.isoformat()
        return super().default(obj)

def save_json(path, data):
    with open(path, 'w') as f:
        json.dump(data, f, cls=CustomJSONEncoder, indent=2)


def generate_meta_data():
    accounts = []
    campaigns = []
    ad_sets = []
    ads = []
    creatives = []
    audiences = []
    
    daily_summaries_campaign = []
    daily_summaries_ad_set = []
    daily_summaries_ad = []
    demographics = []

    # 3 Ad Accounts
    for i in range(1, 4):
        acc = {
            "fb_account_id": f"act_{random.randint(100000000000000, 999999999999999)}",
            "name": f"Mock Meta Account {i}",
            "currency": "USD",
            "timezone": "America/Los_Angeles",
            "pixel_id": f"pixel_{random.randint(100000000000000, 999999999999999)}"
        }
        accounts.append(acc)

    # 50 Creative Assets
    creative_types = ["IMAGE", "VIDEO", "CAROUSEL"]
    for i in range(1, 51):
        c = {
            "id": i,
            "source": "META_IMPORT",
            "external_id": f"creative_{random.randint(100000000000000, 999999999999999)}",
            "name": f"Creative Asset {i}",
            "asset_type": random.choice(creative_types),
            "file_url": f"https://mock-storage.com/creative_{i}.jpg",
            "text_content": {
                "headline": f"Amazing Offer {i}",
                "body": "Buy now and save 20% on your first order.",
                "cta": "LEARN_MORE"
            },
            "ai_analysis_json": {
                "hook_score": random.randint(4, 10),
                "visual_score": random.randint(5, 10),
                "copy_score": random.randint(6, 10)
            },
            "ai_summary": "Strong visual but weak hook." if random.random() < 0.3 else "Excellent overall ad creative."
        }
        creatives.append(c)

    # Audiences (per account)
    for acc in accounts:
        for _ in range(2): # 2 audiences per account
            aud = {
                "user_id": 1,
                "ad_account_id": acc["fb_account_id"],
                "meta_audience_id": f"aud_{random.randint(100000000000000, 999999999999999)}",
                "audience_type": "WARM",
                "subtype": "WEBSITE",
                "name": f"Website Visitors 30 Days - {acc['name']}",
                "description": "Retargeting audience",
                "record_count": random.randint(10000, 50000),
                "status": "READY"
            }
            audiences.append(aud)

    # Scenarios for Campaigns
    scenarios = ["high_performing", "average", "underperforming", "fatigue", "seasonal"]
    objectives = ["SALES", "LEADS", "TRAFFIC", "AWARENESS", "APP_PROMOTION"]

    # 8 Campaigns
    for i in range(1, 9):
        acc = random.choice(accounts)
        scenario = random.choice(scenarios)
        obj = random.choice(objectives)
        
        c = {
            "fb_campaign_id": f"camp_{random.randint(100000000000000, 999999999999999)}",
            "ad_account_id": acc["fb_account_id"],
            "name": f"{obj} Campaign - {scenario.capitalize()} ({i})",
            "status": "ACTIVE",
            "objective": obj,
            "daily_budget": random.choice([50, 100, 200, 500]),
            "start_time": (datetime.now() - timedelta(days=30)).isoformat(),
            "scenario": scenario # For internal generation logic
        }
        campaigns.append(c)

    # 20 Ad Sets (distribute among campaigns)
    for i in range(1, 21):
        camp = campaigns[i % len(campaigns)]
        ad_set = {
            "fb_ad_set_id": f"adset_{random.randint(100000000000000, 999999999999999)}",
            "campaign_id": camp["fb_campaign_id"],
            "name": f"Ad Set {i} - {camp['name']}",
            "status": "ACTIVE",
            "budget_type": "DAILY",
            "budget_value": camp["daily_budget"] / (20/8), # roughly dividing
            "targeting": {"age_min": 18, "age_max": 65, "geo_locations": {"countries": ["US"]}},
            "scenario": camp["scenario"]
        }
        ad_sets.append(ad_set)

    # 50 Ads (distribute among ad sets)
    for i in range(1, 51):
        ad_set = ad_sets[i % len(ad_sets)]
        cr = creatives[i % len(creatives)]
        ad = {
            "fb_ad_id": f"ad_{random.randint(100000000000000, 999999999999999)}",
            "ad_set_id": ad_set["fb_ad_set_id"],
            "creative_id": cr["id"],
            "name": f"Ad {i} - {cr['name']}",
            "status": "ACTIVE",
            "effective_status": "ACTIVE"
        }
        ads.append(ad)

    # Metrics Generation (14 days)
    today = date.today()
    
    # Helper for metrics
    def generate_metrics(scenario, day_index, base_spend):
        spend = base_spend * random.uniform(0.9, 1.1)
        
        cpc_base = 1.0
        cpa_base = 20.0
        cpm_base = 10.0
        
        if scenario == "high_performing":
            cpc_base = 0.5
            cpa_base = 10.0
            roas = random.uniform(3.0, 5.0)
        elif scenario == "underperforming":
            cpc_base = 2.5
            cpa_base = 50.0
            roas = random.uniform(0.5, 0.9)
        elif scenario == "fatigue":
            # CPC increases over time
            cpc_base = 1.0 + (day_index * 0.15)
            cpa_base = 20.0 + (day_index * 2.0)
            roas = max(0.5, 2.0 - (day_index * 0.1))
        elif scenario == "seasonal":
            # Peaks in the middle of the 14 days
            peak = 1.0 + (7 - abs(7 - day_index)) * 0.2
            cpc_base = 1.5 / peak
            cpa_base = 25.0 / peak
            roas = 1.5 * peak
        else: # average
            cpc_base = 1.2
            cpa_base = 25.0
            roas = random.uniform(1.2, 2.0)
            
        cpc = cpc_base * random.uniform(0.9, 1.1)
        cpa = cpa_base * random.uniform(0.9, 1.1)
        cpm = cpm_base * random.uniform(0.9, 1.1)
        
        clicks = int(spend / cpc) if cpc > 0 else 0
        impressions = int((spend / cpm) * 1000) if cpm > 0 else 0
        conversions = int(spend / cpa) if cpa > 0 else 0
        revenue = spend * roas
        ctr = (clicks / impressions * 100) if impressions > 0 else 0
        frequency = random.uniform(1.1, 2.5)
        
        return {
            "spend": round(spend, 2),
            "impressions": impressions,
            "clicks": clicks,
            "reach": int(impressions / frequency),
            "conversions": conversions,
            "revenue": round(revenue, 2),
            "ctr": round(ctr, 2),
            "cpc": round(cpc, 2),
            "cpm": round(cpm, 2),
            "cpa": round(cpa, 2),
            "roas": round(roas, 2),
            "frequency": round(frequency, 2)
        }

    for d in range(14):
        current_date = today - timedelta(days=13 - d)
        date_str = current_date.isoformat()
        
        for camp in campaigns:
            scenario = camp["scenario"]
            camp_metrics = generate_metrics(scenario, d, camp["daily_budget"])
            camp_metrics["campaign_id"] = camp["fb_campaign_id"]
            camp_metrics["date"] = date_str
            daily_summaries_campaign.append(camp_metrics)
            
            # Demographics
            for breakdown in ["age", "gender"]:
                if breakdown == "age":
                    values = ["18-24", "25-34", "35-44", "45-54"]
                else:
                    values = ["male", "female"]
                    
                for v in values:
                    share = random.uniform(0.1, 0.5)
                    demographics.append({
                        "date": date_str,
                        "level": "campaign",
                        "campaign_id": camp["fb_campaign_id"],
                        "breakdown_type": breakdown,
                        "breakdown_value": v,
                        "impressions": int(camp_metrics["impressions"] * share),
                        "clicks": int(camp_metrics["clicks"] * share),
                        "spend": round(camp_metrics["spend"] * share, 2),
                        "reach": int(camp_metrics["reach"] * share),
                        "ctr": round(camp_metrics["ctr"], 2) # Simplified
                    })
        
        for ad_set in ad_sets:
            scenario = ad_set["scenario"]
            adset_metrics = generate_metrics(scenario, d, ad_set["budget_value"])
            adset_metrics["ad_set_id"] = ad_set["fb_ad_set_id"]
            adset_metrics["date"] = date_str
            daily_summaries_ad_set.append(adset_metrics)
            
        for ad in ads:
            # find ad set to inherit budget approx
            parent_ad_set = next(a for a in ad_sets if a["fb_ad_set_id"] == ad["ad_set_id"])
            scenario = parent_ad_set["scenario"]
            # approx 2-3 ads per ad set
            ad_metrics = generate_metrics(scenario, d, parent_ad_set["budget_value"] / 2.5)
            ad_metrics["ad_id"] = ad["fb_ad_id"]
            ad_metrics["date"] = date_str
            daily_summaries_ad.append(ad_metrics)

    # Save Meta Data
    save_json(os.path.join(META_DIR, 'ad_accounts.json'), accounts)
    save_json(os.path.join(META_DIR, 'campaigns.json'), [{"fb_campaign_id": c["fb_campaign_id"], "ad_account_id": c["ad_account_id"], "name": c["name"], "status": c["status"], "objective": c["objective"], "daily_budget": c["daily_budget"], "start_time": c["start_time"]} for c in campaigns])
    save_json(os.path.join(META_DIR, 'ad_sets.json'), [{"fb_ad_set_id": a["fb_ad_set_id"], "campaign_id": a["campaign_id"], "name": a["name"], "status": a["status"], "budget_type": a["budget_type"], "budget_value": a["budget_value"], "targeting": a["targeting"]} for a in ad_sets])
    save_json(os.path.join(META_DIR, 'ads.json'), ads)
    save_json(os.path.join(META_DIR, 'creatives.json'), creatives)
    save_json(os.path.join(META_DIR, 'audiences.json'), audiences)
    save_json(os.path.join(META_DIR, 'daily_summaries_campaign.json'), daily_summaries_campaign)
    save_json(os.path.join(META_DIR, 'daily_summaries_ad_set.json'), daily_summaries_ad_set)
    save_json(os.path.join(META_DIR, 'daily_summaries_ad.json'), daily_summaries_ad)
    save_json(os.path.join(META_DIR, 'demographics.json'), demographics)
    
    return len(accounts), len(campaigns), len(ad_sets), len(ads), len(creatives), len(audiences), len(daily_summaries_campaign)

def generate_google_data():
    accounts = []
    campaigns = []
    ad_groups = []
    ads = []
    daily_summaries = []

    # 1 Ad Account
    acc = {
        "id": 1,
        "google_account_id": f"g_act_{random.randint(1000000000, 9999999999)}",
        "name": "Mock Google Ads Account",
        "currency_code": "USD",
        "time_zone": "America/Los_Angeles"
    }
    accounts.append(acc)

    scenarios = ["high_performing", "average", "underperforming", "fatigue", "seasonal"]
    campaign_types = ["SEARCH", "PERFORMANCE_MAX", "DISPLAY", "VIDEO"]
    
    # 5 Campaigns
    for i in range(1, 6):
        scenario = random.choice(scenarios)
        c_type = random.choice(campaign_types)
        c = {
            "campaign_id": f"g_camp_{random.randint(100000000000000, 999999999999999)}",
            "ad_account_id": acc["google_account_id"],
            "name": f"{c_type} Campaign - {scenario.capitalize()} ({i})",
            "status": "ENABLED",
            "campaign_type": c_type,
            "bidding_strategy": "TARGET_ROAS" if c_type == "PERFORMANCE_MAX" else "MAXIMIZE_CLICKS",
            "daily_budget": random.choice([100, 250, 500]),
            "start_time": (datetime.now() - timedelta(days=30)).isoformat(),
            "scenario": scenario
        }
        campaigns.append(c)

    # 15 Ad Groups
    for i in range(1, 16):
        camp = campaigns[i % len(campaigns)]
        ag = {
            "ad_group_id": f"g_adg_{random.randint(100000000000000, 999999999999999)}",
            "campaign_id": camp["campaign_id"],
            "name": f"Ad Group {i} - {camp['name']}",
            "status": "ENABLED",
            "cpc_bid_micros": int(random.uniform(1.0, 5.0) * 1000000),
            "scenario": camp["scenario"]
        }
        ad_groups.append(ag)

    # 40 Ads
    for i in range(1, 41):
        ag = ad_groups[i % len(ad_groups)]
        ad = {
            "ad_id": f"g_ad_{random.randint(100000000000000, 999999999999999)}",
            "ad_group_id": ag["ad_group_id"],
            "status": "ENABLED",
            "ad_type": "RESPONSIVE_SEARCH_AD",
            "headlines": [{"text": f"Headline A {i}"}, {"text": f"Headline B {i}"}],
            "descriptions": [{"text": "Buy our awesome product"}, {"text": "Best in the market"}],
            "final_urls": ["https://example.com/landing"]
        }
        ads.append(ad)

    # Metrics Generation (14 days)
    today = date.today()
    for d in range(14):
        current_date = today - timedelta(days=13 - d)
        date_str = current_date.isoformat()
        
        for camp in campaigns:
            scenario = camp["scenario"]
            budget = camp["daily_budget"]
            
            cost = budget * random.uniform(0.8, 1.2)
            cpc_base = 2.0
            cpa_base = 40.0
            
            if scenario == "high_performing":
                cpc_base = 1.0; cpa_base = 15.0; roas = 4.0
            elif scenario == "underperforming":
                cpc_base = 4.0; cpa_base = 80.0; roas = 0.8
            elif scenario == "fatigue":
                cpc_base = 1.5 + (d * 0.2); cpa_base = 30.0 + (d * 3.0); roas = 2.0 - (d * 0.1)
            elif scenario == "seasonal":
                peak = 1.0 + (7 - abs(7 - d)) * 0.2
                cpc_base = 2.0 / peak; cpa_base = 40.0 / peak; roas = 1.5 * peak
            else:
                cpc_base = 2.5; cpa_base = 45.0; roas = 1.5
                
            cpc = cpc_base * random.uniform(0.9, 1.1)
            cpa = cpa_base * random.uniform(0.9, 1.1)
            
            clicks = int(cost / cpc)
            impressions = clicks * random.randint(15, 30) # CTR ~ 3-6%
            conversions = float(cost / cpa)
            conversion_value = cost * roas
            ctr = (clicks / impressions * 100) if impressions > 0 else 0
            
            camp_metrics = {
                "campaign_id": camp["campaign_id"],
                "date": date_str,
                "cost": round(cost, 2),
                "impressions": impressions,
                "clicks": clicks,
                "conversions": round(conversions, 2),
                "conversion_value": round(conversion_value, 2),
                "ctr": round(ctr, 2),
                "average_cpc": round(cpc, 2),
                "cost_per_conversion": round(cpa, 2),
                "roas": round(roas, 2),
                "average_quality_score": round(random.uniform(4.0, 9.0), 1),
                "search_impression_share": round(random.uniform(0.2, 0.9), 2)
            }
            daily_summaries.append(camp_metrics)

    # Save Google Data
    save_json(os.path.join(GOOGLE_DIR, 'campaigns.json'), [{"campaign_id": c["campaign_id"], "ad_account_id": c["ad_account_id"], "name": c["name"], "status": c["status"], "campaign_type": c["campaign_type"], "bidding_strategy": c["bidding_strategy"], "daily_budget": c["daily_budget"], "start_time": c["start_time"]} for c in campaigns])
    save_json(os.path.join(GOOGLE_DIR, 'ad_groups.json'), [{"ad_group_id": a["ad_group_id"], "campaign_id": a["campaign_id"], "name": a["name"], "status": a["status"], "cpc_bid_micros": a["cpc_bid_micros"]} for a in ad_groups])
    save_json(os.path.join(GOOGLE_DIR, 'ads.json'), ads)
    save_json(os.path.join(GOOGLE_DIR, 'metrics.json'), daily_summaries)
    
    return len(campaigns), len(ad_groups), len(ads), len(daily_summaries)

if __name__ == "__main__":
    print("Generating Meta Mock Data...")
    m_acc, m_camp, m_adsets, m_ads, m_creatives, m_aud, m_sum = generate_meta_data()
    print("Generating Google Mock Data...")
    g_camp, g_adgroups, g_ads, g_sum = generate_google_data()
    
    print("\n--- Validation Report ---")
    print(f"Meta Accounts: {m_acc}")
    print(f"Meta Campaigns: {m_camp}")
    print(f"Meta Ad Sets: {m_adsets}")
    print(f"Meta Ads: {m_ads}")
    print(f"Meta Creatives: {m_creatives}")
    print(f"Meta Audiences: {m_aud}")
    print(f"Meta Daily Summaries (Campaign): {m_sum}")
    print(f"Google Campaigns: {g_camp}")
    print(f"Google Ad Groups: {g_adgroups}")
    print(f"Google Ads: {g_ads}")
    print(f"Google Daily Summaries: {g_sum}")
    print("Successfully generated all mock datasets with realistic metrics and schema-compliant formatting.")
