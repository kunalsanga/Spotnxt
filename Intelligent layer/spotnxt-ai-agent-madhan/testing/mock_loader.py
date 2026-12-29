import os
import json
from collections import defaultdict

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
META_DIR = os.path.join(BASE_DIR, 'mock_data', 'meta')

def load_json(filename):
    with open(os.path.join(META_DIR, filename), 'r') as f:
        return json.load(f)

def build_mock_meta_ads_data():
    """
    Stitches the JSON mock data into the tree structure expected by `ads_audit_node`.
    Tree: Campaign -> Ad Set -> Ad
    With daily_summaries at each level.
    """
    campaigns = load_json('campaigns.json')
    ad_sets = load_json('ad_sets.json')
    ads = load_json('ads.json')
    creatives = load_json('creatives.json')
    
    ds_camp = load_json('daily_summaries_campaign.json')
    ds_adset = load_json('daily_summaries_ad_set.json')
    ds_ad = load_json('daily_summaries_ad.json')
    
    # Map creatives for easy lookup
    creatives_by_id = {c['id']: c for c in creatives}
    
    # Group summaries
    sum_by_camp = defaultdict(list)
    for s in ds_camp:
        # map `date` to `date_start` for compatibility
        s['date_start'] = s['date']
        s['results'] = s.get('conversions', 0)
        s['purchases'] = s.get('conversions', 0)
        sum_by_camp[s['campaign_id']].append(s)
        
    sum_by_adset = defaultdict(list)
    for s in ds_adset:
        s['date_start'] = s['date']
        s['results'] = s.get('conversions', 0)
        s['purchases'] = s.get('conversions', 0)
        sum_by_adset[s['ad_set_id']].append(s)
        
    sum_by_ad = defaultdict(list)
    for s in ds_ad:
        s['date_start'] = s['date']
        s['results'] = s.get('conversions', 0)
        s['purchases'] = s.get('conversions', 0)
        sum_by_ad[s['ad_id']].append(s)
        
    # Group ads by ad_set
    ads_by_adset = defaultdict(list)
    for a in ads:
        a_id = a['fb_ad_id']
        creative = creatives_by_id.get(a.get('creative_id', 0), {})
        
        ad_dict = {
            "id": a_id,
            "fb_ad_id": a_id,
            "name": a['name'],
            "status": a['status'],
            "adset_id": a['ad_set_id'],
            "image_url": creative.get('file_url'),
            "body": creative.get('text_content', {}).get('body'),
            "headline": creative.get('text_content', {}).get('headline'),
            "ai_analysis_json": creative.get('ai_analysis_json', {}),
            "daily_summaries": sum_by_ad.get(a_id, [])
        }
        ads_by_adset[a['ad_set_id']].append(ad_dict)
        
    # Group ad sets by campaign
    adsets_by_camp = defaultdict(list)
    for s in ad_sets:
        s_id = s['fb_ad_set_id']
        s_dict = {
            "id": s_id,
            "fb_ad_set_id": s_id,
            "name": s['name'],
            "status": s['status'],
            "campaign_id": s['campaign_id'],
            "daily_budget": s.get('budget_value', 0),
            "optimization_goal": "OFFSITE_CONVERSIONS",
            "targeting": s.get('targeting', {}),
            "ads": ads_by_adset.get(s_id, []),
            "daily_summaries": sum_by_adset.get(s_id, [])
        }
        adsets_by_camp[s['campaign_id']].append(s_dict)
        
    # Build Campaign Tree
    tree = []
    for c in campaigns:
        c_id = c['fb_campaign_id']
        
        # calculate total metrics for campaign
        total_spend = sum([s['spend'] for s in sum_by_camp.get(c_id, [])])
        total_imps = sum([s['impressions'] for s in sum_by_camp.get(c_id, [])])
        total_clicks = sum([s['clicks'] for s in sum_by_camp.get(c_id, [])])
        total_convs = sum([s.get('conversions', 0) for s in sum_by_camp.get(c_id, [])])
        
        c_dict = {
            "id": c_id,
            "fb_campaign_id": c_id,
            "name": c['name'],
            "status": c['status'],
            "objective": c['objective'],
            "daily_budget": c.get('daily_budget', 0),
            "ad_sets": adsets_by_camp.get(c_id, []),
            "daily_summaries": [{
                "date": "total",
                "date_start": "total",
                "spend": total_spend,
                "impressions": total_imps,
                "clicks": total_clicks,
                "reach": total_imps,
                "conversions": total_convs,
                "results": total_convs,
                "ctr": (total_clicks / total_imps * 100) if total_imps else 0,
                "cpc": (total_spend / total_clicks) if total_clicks else 0
            }]
        }
        tree.append(c_dict)
        
    return tree

def build_mock_demographics():
    demo = load_json('demographics.json')
    raw = {"campaign": {}, "adset": {}, "ad": {}}
    
    for record in demo:
        level = record['level'] # "campaign"
        entity_id = record['campaign_id']
        b_type = record['breakdown_type']
        
        if entity_id not in raw[level]:
            raw[level][entity_id] = {}
        if b_type not in raw[level][entity_id]:
            raw[level][entity_id][b_type] = []
            
        raw[level][entity_id][b_type].append(record)
        
    return raw

def get_initial_state():
    ads_data = build_mock_meta_ads_data()
    demographics_raw = build_mock_demographics()
    
    return {
        "ads_data": ads_data,
        "meta_ads_data": ads_data,
        "audience_demographics_raw": demographics_raw,
        "platform": "meta",
        "ad_account_id": "act_mock123",
        "user_id": 1,
        "intent": "EXECUTE",
        "tool": "audit",
        "messages": [("user", "Run complete audit on my ad account and analyze creative fatigue")],
        "mode": "normal_audit",
        "access_token": "mock_token"
    }

if __name__ == "__main__":
    state = get_initial_state()
    print(f"Loaded {len(state['ads_data'])} campaigns.")
    print("Demographics loaded for:", len(state['audience_demographics_raw']['campaign']), "campaigns.")
