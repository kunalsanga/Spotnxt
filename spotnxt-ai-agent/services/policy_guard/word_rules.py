# services/policy_guard/word_rules.py

def check_word_rules(text):
    # 👇 DEFINE YOUR KEYWORDS HERE
    RESTRICTED_KEYWORDS = {
        "FINANCIAL_SERVICES": [
            "bitcoin", "crypto", "cryptocurrency", "token", "wallet", 
            "trading", "forex", "investment", "loan", "credit"
        ],
        "HEALTH": [
            "weight loss", "fat burner", "cure", "before and after"
        ],
        "DATING": [
            "meet singles", "dating app", "find love"
        ]
    }

    BLOCKED_KEYWORDS = {
        "SCAM": ["guaranteed returns", "100% safe", "risk-free", "double your money"],
        "HATE": ["hate", "violence"]
    }

    # 1. Check Blocked First
    for category, words in BLOCKED_KEYWORDS.items():
        for word in words:
            if word in text:
                return {"status": "BLOCKED", "reason": f"Contains blocked term: {word}"}

    # 2. Check Restricted Second
    for category, words in RESTRICTED_KEYWORDS.items():
        for word in words:
            if word in text:
                return {"status": "RESTRICTED", "reason": f"Falls under {category} category"}

    return None