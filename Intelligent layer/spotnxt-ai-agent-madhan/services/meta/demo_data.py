DEMO_CAMPAIGNS = {
    "data": [
        {
            "id": "12345678901",
            "name": "Demo Campaign - AI Audit",
            "status": "ACTIVE",
            "objective": "OUTCOME_SALES",
            "special_ad_categories": [],
            "daily_budget": "50000",
            "lifetime_budget": "0",
            "buying_type": "AUCTION",
            "bid_strategy": "LOWEST_COST_WITHOUT_CAP"
        }
    ]
}

DEMO_ADSETS = {
    "data": [
        {
            "id": "12345678902",
            "name": "Demo Ad Set 1",
            "status": "ACTIVE",
            "daily_budget": "50000",
            "lifetime_budget": "0",
            "targeting": {
                "age_min": 18,
                "age_max": 65,
                "geo_locations": {"countries": ["US"]}
            },
            "optimization_goal": "CONVERSIONS",
            "billing_event": "IMPRESSIONS",
            "bid_strategy": "LOWEST_COST_WITHOUT_CAP",
            "campaign_id": "12345678901",
            "promoted_object": {"pixel_id": "99999999"}
        }
    ]
}

DEMO_ADS = {
    "data": [
        {
            "id": "12345678903",
            "name": "Demo Ad 1",
            "status": "ACTIVE",
            "adset_id": "12345678902",
            "creative": {
                "id": "12345678904",
                "name": "Demo Creative",
                "title": "Boost Your Sales",
                "body": "Use our AI tool to double your ROAS.",
                "image_url": "https://via.placeholder.com/600"
            }
        }
    ]
}

DEMO_INSIGHTS = {
    "data": [
        {
            "spend": "1500.50",
            "impressions": "50000",
            "clicks": "1200",
            "cpc": "1.25",
            "cpm": "30.01",
            "ctr": "2.4",
            "conversions": "45",
            "cost_per_conversion": "33.34",
            "reach": "45000"
        }
    ]
}

def get_demo_response(method: str, endpoint: str, **kwargs) -> dict:
    # Mutations (POST/PUT/DELETE)
    if method != "GET":
        return {"id": "demo_generated_id_12345", "status": "success", "demo_mode": True}

    # GET requests
    if "campaigns" in endpoint:
        return DEMO_CAMPAIGNS
    elif "adsets" in endpoint:
        return DEMO_ADSETS
    elif "ads" in endpoint:
        return DEMO_ADS
    elif "insights" in endpoint:
        return DEMO_INSIGHTS
    elif "adcreatives" in endpoint:
        return {"data": [{"id": "12345678904"}]}
    
    # Catch-all for entity details (like GET act_123)
    return {
        "id": endpoint.split("/")[-1],
        "name": "Demo Entity",
        "status": "ACTIVE",
        "currency": "USD",
        "timezone_name": "America/Los_Angeles"
    }
