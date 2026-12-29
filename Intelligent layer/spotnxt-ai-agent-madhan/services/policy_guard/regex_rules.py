import re

# 🔴 HARD BLOCKS: These phrases are illegal/prohibited.
# If found, the agent stops immediately.
BLOCKED_PATTERNS = [
    (r"\bguaranteed\s+(return|profit|income|win)\b", "Promising guaranteed returns is strictly prohibited."),
    (r"\b(100%|hundred percent)\s+(safe|secure|guarantee)\b", "Absolute safety claims ('100% safe') are not allowed."),
    (r"\brisk[\s-]?free\b", "You cannot claim any financial product is 'risk-free'."),
    (r"\b(insider|secret)\s+(tip|info|strategy)\b", "Implies insider trading or misleading 'secrets'."),
    (r"\b(double|triple)\s+your\s+money\b", "Get-rich-quick claims are banned."),
    (r"\bno\s+loss\b", "Implying 'no loss' is a deceptive claim."),
]

# 🟡 RESTRICTED FLAGS: These are allowed but require a Disclaimer + Consent.
# If found, the agent asks: "This is risky. Proceed?"
RESTRICTED_PATTERNS = [
    (r"\b(forex|crypto|bitcoin|stock|share|trading)\b", "Trading products fall under 'Financial Services' restrictions."),
    (r"\b(loan|lending|credit|apr|interest rate)\b", "Lending products must follow RBI disclosure rules."),
    (r"₹?\s?\d+\s?(daily|per day|weekly|monthly)\b", "Specific income claims typically require income verification."),
    (r"\d+%\s?(profit|return|gain)", "Percentage return claims require a Key Fact Statement (KFS)."),
    (r"\b(instant|immediate)\s+(approval|cash|transfer)\b", "Claims of 'instant' processing must be qualified."),
]

def check_regex_rules(text: str):
    """
    Scans text for prohibited or restricted patterns.
    Returns a dictionary if a rule is triggered, otherwise None.
    """
    if not text:
        return None

    # 1. Check HARD BLOCKS first (Stop immediately)
    for pattern, reason in BLOCKED_PATTERNS:
        # re.IGNORECASE makes it find "Guaranteed" and "guaranteed"
        if re.search(pattern, text, re.IGNORECASE):
            return {
                "status": "BLOCKED",
                "reason": f"Security Protocol Violation: {reason}"
            }

    # 2. Check RESTRICTED FLAGS next (Trigger Consent)
    for pattern, reason in RESTRICTED_PATTERNS:
        if re.search(pattern, text, re.IGNORECASE):
            return {
                "status": "RESTRICTED",
                "reason": reason
            }

    # 3. If clean, return None (Let the LLM decide)
    return None