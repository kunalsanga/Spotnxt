from agents.state import AgentState
# ----------------------------------
# CREATIVE FRAMEWORK DETECTOR NODE
# ----------------------------------

FRAMEWORK_MAP = {
    ("D2C", "IMAGE"): "PAS",
    ("D2C", "CAROUSEL"): "BEFORE_AFTER",
    ("D2C", "VIDEO"): "UGC",

    ("FINTECH", "IMAGE"): "PAS",
    ("FINTECH", "CAROUSEL"): "AIDA",
    ("FINTECH", "VIDEO"): "PERSONAL_STORY",

    ("SAAS", "IMAGE"): "AIDA",
    ("SAAS", "CAROUSEL"): "CAROUSEL_SEQUENCE",
    ("SAAS", "VIDEO"): "UGC",

    ("HEALTHCARE", "IMAGE"): "PAS",
    ("HEALTHCARE", "VIDEO"): "PERSONAL_STORY",

    ("FITNESS", "IMAGE"): "BEFORE_AFTER",
    ("FITNESS", "VIDEO"): "UGC",

    ("GENERAL", "IMAGE"): "4U",
    ("GENERAL", "CAROUSEL"): "CAROUSEL_SEQUENCE",
}

FRAMEWORK_REASON = {
    "PAS": "Best for clearly communicating a problem and solution",
    "AIDA": "Guides attention → interest → action",
    "BEFORE_AFTER": "Shows clear transformation",
    "UGC": "Feels authentic and relatable",
    "PERSONAL_STORY": "Builds trust through narrative",
    "CAROUSEL_SEQUENCE": "Each slide advances the story",
    "4U": "Clarifies value quickly",
}


async def detect_frameworks_node(state: AgentState):
    new_state = dict(state)
    creatives = new_state.get("creatives", [])

    for c in creatives:
        business = c.get("business_type", "GENERAL")
        creative_type = c.get("creative_type", "IMAGE")

        framework = FRAMEWORK_MAP.get(
            (business, creative_type),
            "PAS"  # safe default
        )

        c["framework"] = framework
        c["framework_reason"] = FRAMEWORK_REASON.get(
            framework,
            "Framework selected based on creative context"
        )

    # Update new state
    new_state["creatives"] = creatives
    
    return new_state