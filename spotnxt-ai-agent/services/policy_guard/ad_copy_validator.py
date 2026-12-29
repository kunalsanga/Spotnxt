# services/policy_guard/ad_copy_validator.py
"""
Meta Ad Policy Validation Layer

Performs structured validation of ad parameters BEFORE calling Meta APIs.
This catches policy violations early, preventing wasted API calls and 
storing a compliance audit trail.

Checks (in order):
  1. Parameter completeness & budget minimums
  2. Personal attributes in ad copy
  3. Prohibited / blocked content
  4. Restricted categories (financial, health, dating)
  5. Unrealistic claims
  6. Disallowed targeting combinations
"""

import re
import logging
from typing import Dict, Any, List, Optional

log = logging.getLogger("policy.ad_copy_validator")

# ---------------------------------------------------------------------------
# Valid Meta ODAX Objectives
# ---------------------------------------------------------------------------
VALID_OBJECTIVES = {
    "OUTCOME_TRAFFIC",
    "OUTCOME_LEADS",
    "OUTCOME_SALES",
    "OUTCOME_AWARENESS",
    "OUTCOME_ENGAGEMENT",
    "OUTCOME_APP_PROMOTION",
}

# Minimum daily budget in currency smallest unit (cents / paise etc.)
MIN_DAILY_BUDGET = 100  # e.g. $1 = 100 cents

# ---------------------------------------------------------------------------
# Policy Rule Definitions
# ---------------------------------------------------------------------------

# HARD BLOCK — ad will not be published if any of these are found in ad copy
PERSONAL_ATTRIBUTE_PATTERNS = [
    (r"\b(your\s+)?(race|ethnicity|religion|faith|sexual\s+orientation|gender\s+identity)\b",
     "Personal attribute targeting is prohibited (race/religion/sexual orientation/gender identity)."),
    (r"\b(are\s+you\s+)?(diabetic|depressed|overweight|obese|anxious|lonely|single|unemployed|broke)\b",
     "Ad copy must not imply or target personal health, financial, or relationship status."),
    (r"\b(if\s+you\s+are|for\s+people\s+who\s+are|targeting\s+those\s+who)\b",
     "Ad copy must not explicitly segment audiences by personal attributes."),
]

PROHIBITED_CONTENT_PATTERNS = [
    (r"\b(before\s+and\s+after|before\s*&\s*after)\b",
     "Before-and-after imagery or language is prohibited in health/beauty ads."),
    (r"\b(cure|permanent\s+cure|instant\s+cure)\b",
     "Claims of curing medical conditions are not allowed."),
    (r"\bguaranteed?\s+(result|weight\s+loss|income|profit|return)\b",
     "Guaranteed results claims are prohibited."),
    (r"\b100%\s*(effective|guaranteed|safe|natural)\b",
     "Absolute claims (100% effective, 100% safe) are not allowed."),
    (r"\b(click\s+bait|shock(ing)?)\b",
     "Sensationalist or clickbait language is not allowed."),
    (r"\b(fake|false|mislead)\b",
     "Deceptive claims are strictly prohibited."),
]

UNREALISTIC_CLAIMS_PATTERNS = [
    (r"\bearn\s+[\$₹€£]?\d[\d,]*\s*(per\s+day|daily|per\s+hour|hourly|a\s+week|weekly)\b",
     "Specific income claims require verification and are typically prohibited."),
    (r"\blose\s+\d+\s*(kg|lbs?|pound|kilo)\b",
     "Specific weight-loss quantity claims are prohibited without medical evidence."),
    (r"\b(overnight|instantly?|in\s+\d+\s+(hour|minute|second|day)s?)\s+(result|success|profit|income|loss|cure)\b",
     "Overnight or instant result claims are not credible and are prohibited."),
    (r"\b#\s*1\b|\bworld'?s?\s+best\b|\bbest\s+in\s+(the\s+)?world\b",
     "Superlative claims (#1, World's Best) require substantiation."),
]

RESTRICTED_CATEGORY_PATTERNS = [
    (r"\b(forex|crypto|cryptocurrency|bitcoin|ethereum|nft|token|blockchain|trading\s+platform)\b",
     "Financial products in this category require special ad category declaration."),
    (r"\b(loan|personal\s+loan|home\s+loan|mortgage|credit\s+card|insurance)\b",
     "Financial services ads must comply with credit/lending regulations."),
    (r"\b(dating|find\s+(love|a\s+partner|singles)|meet\s+singles|matchmaking)\b",
     "Dating services require special ad category declaration."),
    (r"\b(casino|gambling|bet(ting)?|lottery|poker)\b",
     "Gambling content requires special ad category declaration."),
    (r"\b(weight\s+loss|fat\s+(burn|buster|blast)|diet\s+pill|slim\s+down)\b",
     "Weight-loss ads require careful substantiation and are a restricted category."),
]


# ---------------------------------------------------------------------------
# Helper — scan patterns and collect violations
# ---------------------------------------------------------------------------

def _scan_patterns(
    text: str,
    patterns: List[tuple],
    severity: str,
    rule_name: str,
) -> List[Dict[str, str]]:
    violations = []
    for pattern, message in patterns:
        if re.search(pattern, text, re.IGNORECASE):
            violations.append({
                "rule":     rule_name,
                "severity": severity,
                "message":  message,
                "matched":  pattern,
            })
    return violations


# ---------------------------------------------------------------------------
# Parameter Validation
# ---------------------------------------------------------------------------

def validate_parameters(payload: Dict[str, Any]) -> List[Dict[str, str]]:
    """
    Check 1 — Required fields and structural validity.
    Returns a list of violation dicts (empty = all good).
    """
    violations = []

    required_top = ["campaign_name", "objective", "daily_budget", "targeting", "ad_copy", "creative"]
    for field in required_top:
        if not payload.get(field):
            violations.append({
                "rule": "missing_required_field",
                "severity": "ERROR",
                "message": f"Required field '{field}' is missing or empty.",
            })

    # Objective validity
    objective = payload.get("objective", "")
    if objective and objective not in VALID_OBJECTIVES:
        violations.append({
            "rule": "invalid_objective",
            "severity": "ERROR",
            "message": (
                f"Objective '{objective}' is not a valid ODAX objective. "
                f"Valid values: {sorted(VALID_OBJECTIVES)}"
            ),
        })

    # Budget minimum
    try:
        budget = int(payload.get("daily_budget", 0))
        if budget < MIN_DAILY_BUDGET:
            violations.append({
                "rule": "budget_too_low",
                "severity": "ERROR",
                "message": (
                    f"daily_budget ({budget}) is below the minimum "
                    f"({MIN_DAILY_BUDGET} in currency smallest unit, e.g. 100 = $1)."
                ),
            })
    except (ValueError, TypeError):
        violations.append({
            "rule": "invalid_budget",
            "severity": "ERROR",
            "message": "daily_budget must be a positive integer (amount in smallest currency unit).",
        })

    # Targeting structure
    targeting = payload.get("targeting", {})
    if targeting:
        age_min = targeting.get("age_min")
        age_max = targeting.get("age_max")
        if age_min is not None and age_max is not None:
            if int(age_min) < 18:
                violations.append({
                    "rule": "underage_targeting",
                    "severity": "ERROR",
                    "message": "age_min cannot be less than 18 for standard campaigns.",
                })
            if int(age_min) > int(age_max):
                violations.append({
                    "rule": "invalid_age_range",
                    "severity": "ERROR",
                    "message": "age_min must be less than or equal to age_max.",
                })
        if not targeting.get("locations") and not targeting.get("geo_locations"):
            violations.append({
                "rule": "missing_location",
                "severity": "WARNING",
                "message": "targeting.locations and targeting.geo_locations are both empty; the ad will target all countries.",
            })

    # Creative required fields
    creative = payload.get("creative", {})
    if creative and not creative.get("destination_url"):
        violations.append({
            "rule": "missing_destination_url",
            "severity": "ERROR",
            "message": "creative.destination_url (landing page URL) is required.",
        })

    return violations


# ---------------------------------------------------------------------------
# Main Policy Evaluation Function
# ---------------------------------------------------------------------------

def evaluate_ad_policy(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Full Meta Policy Validation for a campaign creation payload.

    Args:
        payload: The full create-campaign request body.

    Returns:
        {
            "status":     "ALLOWED" | "RESTRICTED" | "REJECTED",
            "violations": [ { "rule": "...", "severity": "ERROR|WARNING", "message": "..." }, ... ]
        }
    """
    all_violations: List[Dict[str, str]] = []

    # -----------------------------------------------------------------------
    # 1. Parameter Validation
    # -----------------------------------------------------------------------
    param_violations = validate_parameters(payload)
    all_violations.extend(param_violations)

    # Build a combined text string from all ad copy fields for pattern scanning
    ad_copy = payload.get("ad_copy", {}) or {}
    copy_text = " ".join([
        ad_copy.get("primary_text", ""),
        ad_copy.get("headline", ""),
        ad_copy.get("description", ""),
        payload.get("campaign_name", ""),
    ]).strip()

    # -----------------------------------------------------------------------
    # 2. Personal Attributes (HARD BLOCK)
    # -----------------------------------------------------------------------
    all_violations.extend(
        _scan_patterns(copy_text, PERSONAL_ATTRIBUTE_PATTERNS, "ERROR", "personal_attributes")
    )

    # -----------------------------------------------------------------------
    # 3. Prohibited Content (HARD BLOCK)
    # -----------------------------------------------------------------------
    all_violations.extend(
        _scan_patterns(copy_text, PROHIBITED_CONTENT_PATTERNS, "ERROR", "prohibited_content")
    )

    # -----------------------------------------------------------------------
    # 4. Restricted Categories (WARNING — needs special_ad_categories)
    # -----------------------------------------------------------------------
    all_violations.extend(
        _scan_patterns(copy_text, RESTRICTED_CATEGORY_PATTERNS, "WARNING", "restricted_category")
    )

    # -----------------------------------------------------------------------
    # 5. Unrealistic Claims (ERROR)
    # -----------------------------------------------------------------------
    all_violations.extend(
        _scan_patterns(copy_text, UNREALISTIC_CLAIMS_PATTERNS, "ERROR", "unrealistic_claim")
    )

    # -----------------------------------------------------------------------
    # 6. Disallowed Targeting Combinations
    # -----------------------------------------------------------------------
    targeting = payload.get("targeting", {}) or {}
    objective = payload.get("objective", "")
    # Under-18 targeting was already caught in parameter validation.
    # Additional: if objective is OUTCOME_SALES and no interests/locations — warn
    if objective == "OUTCOME_SALES" and not targeting.get("interests"):
        all_violations.append({
            "rule": "weak_targeting_for_objective",
            "severity": "WARNING",
            "message": (
                "OUTCOME_SALES campaigns typically perform better with "
                "interest-based targeting. Consider adding interests."
            ),
        })

    # -----------------------------------------------------------------------
    # Determine overall status
    # -----------------------------------------------------------------------
    error_count   = sum(1 for v in all_violations if v["severity"] == "ERROR")
    warning_count = sum(1 for v in all_violations if v["severity"] == "WARNING")

    if error_count > 0:
        status = "REJECTED"
    elif warning_count > 0:
        status = "RESTRICTED"
    else:
        status = "ALLOWED"

    log.info(
        f"[POLICY CHECK] status={status} errors={error_count} warnings={warning_count} "
        f"campaign='{payload.get('campaign_name', 'N/A')}'"
    )

    return {
        "status":     status,
        "violations": all_violations,
    }
