import sys
sys.path.append("c:\\Users\\sekar\\sample\\spotnxt-ai-agent")

from services.meta.campaign_generator import _extract_predefined_adsets

raw_text = """LandMarket App Install Campaign Strategy

Campaign Recommendation
Use 1 App Install Campaign with Campaign Budget Optimization (CBO). Total Daily Budget:
n750/day. Run 3 Ad Sets and place all 5 creatives in each ad set.

Creative Set
1. Your Land. Your Future 2. Verified Properties Only 3. 100+ Properties Available 4. Land Prices
Keep Rising 5. Don't Miss The Next Opportunity
Primary Text Variations
Variation 1: Looking for land in Tamil Nadu? Verified properties, prime locations and trusted
platform. Variation 2: Plots starting from n149/sq.ft. Explore verified land opportunities. Variation 3:
Land prices keep rising. Explore 100+ verified properties today.
Expected Results
Expected CPC: n4–10 Expected App Install Cost: n12–35 Expected Daily Installs: 20–50 Expected
Monthly Installs: 600–1500
Optimization Recommendation
Add district-specific creatives such as: 'Looking for Land in Trichy?' 'Plots Starting at n149/sq.ft in
Salem' Hyper-local creatives can significantly improve CTR and install rates

AdSet 1 – Broad Tamil Nadu
Targeting: Location: Tamil Nadu, Age: 25–55, Interests: Real Estate, Property, Land Investment, Housing.com, 99acres, MagicBricks.
- Your Land. Your Future
- Verified Properties Only
- 100+ Properties Available
- Land Prices Keep Rising
- Don't Miss The Next Opportunity

AdSet 2 – Investor Audience
Targeting: Age: 30–60, Interests: Mutual Funds, Stock Market, Gold Investment, Financial Planning, Wealth Management.
- Your Land. Your Future
- Verified Properties Only
- 100+ Properties Available
- Land Prices Keep Rising
- Don't Miss The Next Opportunity
"""

adsets = _extract_predefined_adsets(raw_text)
print("Parsed Adsets:", len(adsets))
import json
print(json.dumps(adsets, indent=2))
