"""
Brand Configuration for the lending/finance brands.
Contains known Meta page IDs, expected page names, and validation rules.

The original 10 digital-lending brands are preserved as-is. Additional
NBFC/lending brands that are direct competitors of IIFL Finance and
Tata Capital were appended from the same config-driven mechanism; every
new page ID below was verified against the live Meta Ad Library.
"""

from typing import Dict, Any, List


# Original 10 digital-lending brands + direct competitors of IIFL Finance
# and Tata Capital (Indian NBFC/lending companies, all with verified Meta pages).
LENDING_BRANDS: List[str] = [
    "KreditBee",
    "Moneyview",
    "Navi",
    "Fibe",
    "Kissht",
    "CASHe",
    "Stashfin",
    "Lendingkart",
    "InCred",
    "LoanTap",
    # ── Direct competitors of IIFL Finance (gold loans / home loans) ──
    "Muthoot Finance",
    "Manappuram Finance",
    "Muthoot Fincorp",
    "Bajaj Housing Finance",
    "Rupeek",
    # ── Direct competitors of Tata Capital (NBFC personal/business/consumer loans) ──
    "Bajaj Finserv",
    "Piramal Finance",
    "SMFG India Credit",
    "Aditya Birla Finance",
]

# Known Meta Advertiser/Page IDs for lending brands.
# These are CONFIRMED page IDs. The scraper should use these directly
# instead of doing the slow Recon phase.
# Format: {brand_lower: {"page_id": "...", "page_name": "...", "expected_name_variants": [...]}}
KNOWN_LENDING_PAGES: Dict[str, Dict[str, Any]] = {
    "kreditbee": {
        "page_id": "106760462818498",
        "page_name": "KreditBee",
        "expected_name_variants": [
            "kreditbee", "kredit bee", "kreditbe", "kredit-bee",
        ],
        "expected_domain": "kreditbee.in",
        "country": "IN",
    },
    "moneyview": {
        "page_id": "103762270812537",
        "page_name": "Moneyview",
        "expected_name_variants": [
            "moneyview", "money view", "money-view",
        ],
        "expected_domain": "moneyview.in",
        "country": "IN",
    },
    "navi": {
        "page_id": "109847282884934",
        "page_name": "Navi",
        "expected_name_variants": [
            "navi", "navi finserv", "navi technologies",
        ],
        "expected_domain": "navi.com",
        "country": "IN",
    },
    "fibe": {
        "page_id": "104852392034106",
        "page_name": "Fibe",
        "expected_name_variants": [
            "fibe", "fibe loans", "fibe earlysalary",
        ],
        "expected_domain": "fibe.in",
        "country": "IN",
    },
    "kissht": {
        "page_id": "111363374401638",
        "page_name": "Kissht",
        "expected_name_variants": [
            "kissht", "kissht loans", "kissht pay",
        ],
        "expected_domain": "kissht.com",
        "country": "IN",
    },
    "cashe": {
        "page_id": "106324136195840",
        "page_name": "CASHe",
        "expected_name_variants": [
            "cashe", "cashe loans", "cashe financial",
        ],
        "expected_domain": "cashe.co.in",
        "country": "IN",
    },
    "stashfin": {
        "page_id": "109837942891452",
        "page_name": "Stashfin",
        "expected_name_variants": [
            "stashfin", "stash fin", "stashfin loans",
        ],
        "expected_domain": "stashfin.com",
        "country": "IN",
    },
    "lendingkart": {
        "page_id": "508298524681957",
        "page_name": "Lendingkart",
        "expected_name_variants": [
            "lendingkart", "lending kart", "lendingkart technologies",
        ],
        "expected_domain": "lendingkart.com",
        "country": "IN",
    },
    "incred": {
        "page_id": "143027982486067",
        "page_name": "InCred",
        "expected_name_variants": [
            "incred", "incred financial", "incred finance",
        ],
        "expected_domain": "incread.com",
        "country": "IN",
    },
    "loantap": {
        "page_id": "105510935498739",
        "page_name": "LoanTap",
        "expected_name_variants": [
            "loantap", "loan tap", "loantap credit",
        ],
        "expected_domain": "loantap.in",
        "country": "IN",
    },
    # ── Direct competitors of IIFL Finance ──
    # Muthoot Finance runs its Meta campaigns via the group's page
    # "The Muthoot Group" (the standalone "Muthoot Finance" page has no ads).
    "muthoot finance": {
        "page_id": "266556213460081",
        "page_name": "The Muthoot Group",
        "expected_name_variants": [
            "muthoot finance", "the muthoot group", "muthoot",
        ],
        "expected_domain": "muthootfinance.com",
        "country": "IN",
    },
    "manappuram finance": {
        "page_id": "189930561410127",
        "page_name": "Manappuram Finance Limited",
        "expected_name_variants": [
            "manappuram finance", "manappuram", "manappuram finance limited",
        ],
        "expected_domain": "manappuram.com",
        "country": "IN",
    },
    "muthoot fincorp": {
        "page_id": "100539832725517",
        "page_name": "Muthoot FinCorp ONE",
        "expected_name_variants": [
            "muthoot fincorp", "muthoot fincorp one", "muthootfincorp",
        ],
        "expected_domain": "muthootfincorp.com",
        "country": "IN",
    },
    "bajaj housing finance": {
        "page_id": "106889874092628",
        "page_name": "Bajaj Housing Finance Limited",
        "expected_name_variants": [
            "bajaj housing finance", "bajaj housing finance limited",
            "bajaj housing",
        ],
        "expected_domain": "bajajhousingfinance.in",
        "country": "IN",
    },
    "rupeek": {
        "page_id": "793835664054472",
        "page_name": "Rupeek",
        "expected_name_variants": [
            "rupeek", "rupeek gold loan", "rupeek fintech",
        ],
        "expected_domain": "rupeek.com",
        "country": "IN",
    },
    # ── Direct competitors of Tata Capital ──
    "bajaj finserv": {
        "page_id": "139731946049246",
        "page_name": "Bajaj Finserv",
        "expected_name_variants": [
            "bajaj finserv", "bajajfinserv", "bajaj finance",
        ],
        "expected_domain": "bajajfinserv.in",
        "country": "IN",
    },
    "piramal finance": {
        "page_id": "288283578284787",
        "page_name": "Piramal Finance",
        "expected_name_variants": [
            "piramal finance", "piramal capital", "piramal",
        ],
        "expected_domain": "piramalfinance.com",
        "country": "IN",
    },
    "smfg india credit": {
        "page_id": "901296799967512",
        "page_name": "SMFG India Credit",
        "expected_name_variants": [
            "smfg india credit", "smfg", "fullerton india",
            "fullerton india credit",
        ],
        "expected_domain": "smfgindiacredit.com",
        "country": "IN",
    },
    # Aditya Birla Capital's lending ads run via the group's housing-finance
    # page ("ABC – Aditya Birla Housing Finance"); the standalone
    # "Aditya Birla Finance" page had no active ads when verified.
    "aditya birla finance": {
        "page_id": "1755527671326923",
        "page_name": "ABC – Aditya Birla Housing Finance",
        "expected_name_variants": [
            "aditya birla finance", "aditya birla housing finance",
            "abc aditya birla", "aditya birla capital",
        ],
        "expected_domain": "adityabirlacapital.com",
        "country": "IN",
    },
}

# Niche classification for lending brands
LENDING_NICHE = "fintech_lending"

# Country code for Indian lending brands
LENDING_COUNTRY = "IN"

# Intelligence scoring thresholds (configurable)
SCORING_CONFIG = {
    # Duration thresholds (days)
    "long_running_days": 30,
    "very_long_running_days": 90,

    # Creative reuse thresholds
    "high_reuse_count": 5,
    "very_high_reuse_count": 15,

    # Advertiser scale thresholds
    "large_advertiser_count": 50,
    "very_large_advertiser_count": 100,

    # High-signal creative thresholds
    "high_signal_min_days": 30,
    "high_signal_min_reuse": 5,

    # Estimated spend defaults (INR per day)
    "min_daily_budget_inr": 500,
    "max_daily_budget_inr": 5000,

    # Scoring weights (must sum to 100)
    "weight_days_running": 30,
    "weight_creative_reuse": 25,
    "weight_advertiser_scale": 20,
    "weight_platform_count": 10,
    "weight_has_actual_spend": 15,
}


# Canonical display name per brand key (lowercase).
# Handles legacy competitor_id variants stored in the DB by the sync collection
# scripts (e.g. 'increed' for 'InCred'), so brand-level summaries match all ads.
BRAND_CANONICAL_NAMES: Dict[str, str] = {
    "kreditbee": "KreditBee",
    "moneyview": "Moneyview",
    "navi": "Navi",
    "fibe": "Fibe",
    "kissht": "Kissht",
    "cashe": "CASHe",
    "stashfin": "Stashfin",
    "lendingkart": "Lendingkart",
    "incred": "InCred",
    "increed": "InCred",  # legacy competitor_id used by sync collection scripts
    "loantap": "LoanTap",
    # IIFL Finance competitors (display-lowercase + sync-script cid keys)
    "muthoot finance": "Muthoot Finance",
    "muthoot": "Muthoot Finance",
    "manappuram finance": "Manappuram Finance",
    "manappuram": "Manappuram Finance",
    "muthoot fincorp": "Muthoot Fincorp",
    "muthootfincorp": "Muthoot Fincorp",
    "bajaj housing finance": "Bajaj Housing Finance",
    "bajajhousing": "Bajaj Housing Finance",
    "rupeek": "Rupeek",
    # Tata Capital competitors
    "bajaj finserv": "Bajaj Finserv",
    "bajajfinserv": "Bajaj Finserv",
    "piramal finance": "Piramal Finance",
    "piramal": "Piramal Finance",
    "smfg india credit": "SMFG India Credit",
    "smfg": "SMFG India Credit",
    "fullerton india": "SMFG India Credit",  # former name
    "fullerton": "SMFG India Credit",
    "aditya birla finance": "Aditya Birla Finance",
    "adityabirla": "Aditya Birla Finance",
    "aditya birla capital": "Aditya Birla Finance",
}


def get_canonical_brand_name(brand_name: str) -> str:
    """Map any brand name / competitor_id variant to its canonical display name."""
    if not brand_name:
        return brand_name
    key = brand_name.lower().strip()
    return BRAND_CANONICAL_NAMES.get(key, brand_name.strip())


def get_brand_db_keys(brand_name: str) -> List[str]:
    """
    All lowercase competitor_id values in the DB that belong to this brand,
    including legacy aliases (e.g. 'incred' and 'increed' for 'InCred').
    """
    canonical = get_canonical_brand_name(brand_name)
    keys = [canonical.lower()]
    for key, name in BRAND_CANONICAL_NAMES.items():
        if name == canonical and key not in keys:
            keys.append(key)
    return keys


def get_brand_config(brand_name: str) -> Dict[str, Any]:
    """Get configuration for a brand by name (case-insensitive)."""
    key = brand_name.lower().strip()
    return KNOWN_LENDING_PAGES.get(key, {})


def get_known_page_id(brand_name: str) -> str:
    """Get known Meta page ID for a brand, or empty string if unknown."""
    config = get_brand_config(brand_name)
    return config.get("page_id", "")


def validate_page_name(brand_name: str, resolved_page_name: str) -> Dict[str, Any]:
    """
    Validate that a resolved Meta page matches the expected brand.
    Returns confidence score and validation reason.
    """
    config = get_brand_config(brand_name)
    if not config:
        return {
            "confidence": 0.3,
            "reason": f"No known page config for '{brand_name}'. Manual review required.",
            "status": "REVIEW",
        }

    expected_variants = config.get("expected_name_variants", [])
    resolved_lower = resolved_page_name.lower().strip()

    # Exact match
    if resolved_lower == config.get("page_name", "").lower():
        return {
            "confidence": 1.0,
            "reason": f"Exact match with expected page name '{config['page_name']}'",
            "status": "CONFIRMED",
        }

    # Variant match
    for variant in expected_variants:
        if variant.lower() in resolved_lower or resolved_lower in variant.lower():
            return {
                "confidence": 0.9,
                "reason": f"Resolved name '{resolved_page_name}' matches variant '{variant}'",
                "status": "CONFIRMED",
            }

    # Partial token overlap
    brand_tokens = set(brand_name.lower().split())
    page_tokens = set(resolved_lower.split())
    overlap = brand_tokens & page_tokens
    if overlap:
        confidence = min(0.7, 0.3 + 0.2 * len(overlap))
        return {
            "confidence": confidence,
            "reason": f"Partial token overlap: {overlap}. Review recommended.",
            "status": "REVIEW" if confidence < 0.6 else "CONFIRMED",
        }

    return {
        "confidence": 0.1,
        "reason": f"No name match between '{brand_name}' and '{resolved_page_name}'. Likely wrong page.",
        "status": "REJECTED",
    }
