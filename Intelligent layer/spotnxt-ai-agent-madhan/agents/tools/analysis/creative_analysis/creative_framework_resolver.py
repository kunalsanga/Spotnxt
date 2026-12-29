# agents/tools/analysis/creative_framework_resolver.py

from typing import List, Dict

# ----------------------------------------
# Framework Mapping (Source: your PDF)
# ----------------------------------------

FRAMEWORK_MAP: Dict[str, Dict[str, List[str]]] = {
    "D2C": {
        "STATIC": ["4U", "PAS", "FOMO"],
        "CAROUSEL": ["Before-After", "Carousel Sequence"],
        "UGC": ["Personal Story", "Social Proof"],
        "STORY": ["4U", "FOMO"]
    },
    "LeadGen / Services": {
        "STATIC": ["PAS", "Social Proof"],
        "CAROUSEL": ["PAS", "Carousel Sequence"],
        "UGC": ["Personal Story"],
        "STORY": ["FOMO"]
    },
    "Fintech": {
        "STATIC": ["PAS", "Myth-Truth", "Social Proof"],
        "CAROUSEL": ["PAS", "AIDA", "Carousel Sequence"],
        "UGC": ["Personal Story", "Social Proof"],
        "STORY": ["AIDA", "FOMO"]
    },
    "SaaS": {
        "STATIC": ["4U", "AIDA"],
        "CAROUSEL": ["AIDA", "Feature Stack", "Carousel Sequence"],
        "UGC": ["Personal Story", "Social Proof"],
        "STORY": ["AIDA", "FOMO"]
    }
}


# ----------------------------------------
# Resolver Function
# ----------------------------------------

def resolve_frameworks(
    business_type: str,
    creative_format: str
) -> List[str]:
    """
    Returns the list of valid frameworks
    for a given business type and creative format.
    """

    business_rules = FRAMEWORK_MAP.get(business_type)
    if not business_rules:
        return []

    return business_rules.get(creative_format.upper(), [])
