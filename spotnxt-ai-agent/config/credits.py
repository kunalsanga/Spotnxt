# config/credits.py
"""
Central configuration for AI feature credit costs.
Maps task_type (or feature name) to a fixed credit deduction amount.
"""

FEATURE_CREDIT_COSTS = {
    "ANALYSIS": 5,          # Comprehensive Ad Account Audit
    "CAMPAIGN_CREATION": 3, # New Campaign Generation
    "COMPETITOR": 3,        # Competitor Intelligence Analysis
    "DOCUMENT": 2,          # PDF/CSV/Doc Analysis via Document Intelligence
    "CREATIVE_GEN": 1,      # Standalone Ad Copy/Creative Generation
    "VISUAL_ANALYSIS": 1,   # Standalone Image/Video Vision Analysis
    "IMAGE_GEN": 2,         # AI Image Generation (Gemini/Flux)
    "CHAT": 0,              # General Assistant Chat (Free)
}

# Optional: Default cost if task_type is unrecognized
DEFAULT_TASK_COST = 1
