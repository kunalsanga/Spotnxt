from agents.state import AgentState
from services.policy_guard.policy_engine import evaluate_policy
from services.policy_guard.disclaimer_engine import get_disclaimer
# 👇 IMPORT THE REGEX CHECKER
from services.policy_guard.regex_rules import check_regex_rules 

def policy_guard_node(state: AgentState):
    print("\n🔐 [STEP 2] POLICY GUARD NODE EXECUTED")

    intent = state.get("intent")
    
    # 1. Safety check: Ensure we have text to analyze
    if not intent or "raw_text" not in intent:
        print("⚠️ No intent → skipping policy")
        return {}

    raw_text = intent.get("raw_text", "").strip().lower()

    # -------------------------------------------------------
    # 2. CONSENT BYPASS (Skip policy if user is just answering "Yes")
    # -------------------------------------------------------
    # Only skip if the previous state was actually waiting for consent.
    # This prevents users from bypassing rules by saying "Yes I want to scam people"
    is_awaiting_consent = state.get("awaiting_consent", False)
    
    consent_keywords = ["yes", "sure", "ok", "agree", "proceed", "continue", "accept"]
    is_consent_word = any(raw_text.startswith(w) for w in consent_keywords)

    if is_awaiting_consent and is_consent_word:
        print(f"⏭ Skipping policy evaluation (detected consent reply: '{raw_text}')")
        return {}

    # -------------------------------------------------------
    # 3. ⚡ FAST CHECK: REGEX RULES (The New Part)
    # -------------------------------------------------------
    print(f"⚙️ Checking policy for: '{raw_text}'")
    
    # Check against our local list of banned/risky words
    regex_result = check_regex_rules(raw_text)

    if regex_result:
        print(f"   MATCHED WORD RULE: {regex_result['reason']}")
        
        # Immediate Return (Don't waste money on LLM)
        updates = {
            "policy_decision": regex_result, # Contains 'status' and 'reason'
            "policy_blocked": regex_result["status"] == "BLOCKED"
        }
        
        # If it's RESTRICTED, grab the disclaimer text
        if regex_result["status"] == "RESTRICTED":
             updates["disclaimer"] = get_disclaimer(intent["raw_text"])
             
        return updates

    # -------------------------------------------------------
    # 4. 🧠 SLOW CHECK: LLM ENGINE (Fallback)
    # -------------------------------------------------------
    # If Regex didn't find anything, ask the LLM for a deeper check
    policy_decision = evaluate_policy(intent)

    print(f"🔎 Policy Result: {policy_decision['status']}")

    updates = {"policy_decision": policy_decision}

    if policy_decision["status"] == "RESTRICTED":
        updates["disclaimer"] = get_disclaimer(intent["raw_text"])

    if policy_decision["status"] == "BLOCKED":
        updates["policy_blocked"] = True

    return updates