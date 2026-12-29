# Mock Data for Intelligence Layer

This directory contains synthetically generated, mathematically consistent mock data for both Meta Ads and Google Ads. This data exactly maps to the Pydantic schemas and SQLAlchemy models used in the Intelligence Layer.

## Purpose

The datasets are intended for local development, testing, and UI validation of the dashboard without requiring live Ad Account credentials or API calls to Meta/Google.

## Datasets

### Meta (`meta/`)
- `ad_accounts.json`: 3 Accounts
- `campaigns.json`: 8 Campaigns covering 5 distinct scenarios (high performing, underperforming, fatigue, seasonal, average).
- `ad_sets.json`: 20 Ad Sets mapping to the campaigns.
- `ads.json`: 50 Ads mapping to the ad sets.
- `creatives.json`: 50 Creative Assets containing AI hook/visual scores.
- `audiences.json`: 6 Audience records (WARM/WEBSITE).
- `daily_summaries_campaign.json`: 14 days of metrics.
- `daily_summaries_ad_set.json`: 14 days of metrics.
- `daily_summaries_ad.json`: 14 days of metrics.
- `demographics.json`: Daily age and gender breakdowns for campaigns.

### Google (`google/`)
- `campaigns.json`: 5 Campaigns (SEARCH, PERFORMANCE_MAX, DISPLAY, VIDEO).
- `ad_groups.json`: 15 Ad Groups.
- `ads.json`: 40 Ads (Responsive Search Ads with dynamic headlines/descriptions).
- `metrics.json`: 14 days of daily campaign metrics.

## Schema Mapping

All JSON payloads directly match the attributes of the database models in:
- `models/meta/*`
- `models/google/*`

Metrics such as CTR, CPC, CPA, CPM, and ROAS are generated using actual formulas (e.g. `clicks = spend / CPC`) ensuring that dashboard aggregations sum up correctly.

## How to Use for Testing

You can inject this data in your test scripts or intercept API responses in your services by reading these files. 

Example snippet:
```python
import json

def get_mock_meta_campaigns():
    with open('mock_data/meta/campaigns.json', 'r') as f:
        return json.load(f)
```

## Assumptions Made
- The IDs (`fb_campaign_id`, `ad_id`, etc.) are realistic string identifiers rather than integer sequences, matching Meta's ID format.
- Dates are formatted as ISO 8601 strings.
- Currency is assumed to be USD for generic generation.
