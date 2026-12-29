from services.policy_guard.word_rules import check_word_rules
from services.policy_guard.regex_rules import check_regex_rules

def evaluate_policy(intent: dict) -> dict:
    """
    Meta + RBI Policy Guard
    1. Word rules (Keywords)
    2. Regex rules (Patterns)
    3. Default allow
    """
    text = intent["raw_text"].lower()
    
    # Debug print
    print(f"⚙️ Checking policy for: '{text}'")

    # 1️⃣ Word-based checks
    word_result = check_word_rules(text)
    if word_result:
        print(f"   MATCHED WORD RULE: {word_result['reason']}")
        return word_result

    # 2️⃣ Regex-based checks
    regex_result = check_regex_rules(text)
    if regex_result:
        print(f"   MATCHED REGEX RULE: {regex_result['reason']}")
        return regex_result

    # 3️⃣ Default allow
    print("   ✅ No violations found -> ALLOWED")
    return {
        "status": "ALLOWED"
    }