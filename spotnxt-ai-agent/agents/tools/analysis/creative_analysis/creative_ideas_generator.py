from agents.state import AgentState

# ----------------------------------
# SIMPLE IDEA TEMPLATES
# ----------------------------------
HEADLINE_TEMPLATES = {
    "4U": [
        "Get {benefit} in {timeframe}",
        "{benefit} without {pain}"
    ],
    "PAS": [
        "Struggling with {pain}?",
        "Tired of dealing with {pain}?"
    ],
    "AIDA": [
        "Discover how to {benefit}",
        "Here's how you can {benefit}"
    ]
}

HOOK_TEMPLATES = [
    "This might surprise you...",
    "Most people get this wrong..."
]

CTA_TEMPLATES = [
    "Learn more",
    "Get started",
    "Try it now"
]

# ----------------------------------
# SIMPLIFIED CREATIVE IDEAS NODE
# ----------------------------------
async def creative_ideas_generator_node(state: AgentState):
    new_state = dict(state)
    creatives = new_state.get("creatives", [])
    
    if not creatives:
        return new_state

    for c in creatives:
        framework = c.get("framework", "4U")
        
        # Simple, clean ideas only
        c["ideas"] = {
            "headlines": HEADLINE_TEMPLATES.get(framework, HEADLINE_TEMPLATES["4U"])[:2],
            "hooks": HOOK_TEMPLATES[:2],
            "cta_variations": CTA_TEMPLATES[:2]
        }
        
        # Add 1-2 simple improvement suggestions
        if c.get("score", 0) < 60:
            c["quick_fixes"] = [
                "Make headline more specific",
                "Add a clear call-to-action"
            ]
        else:
            c["quick_fixes"] = [
                "Test different headline variations",
                "Try different audience segments"
            ]

    new_state["creatives"] = creatives
    return new_state