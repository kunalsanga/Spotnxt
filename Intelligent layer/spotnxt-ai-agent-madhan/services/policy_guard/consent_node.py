from agents.state import AgentState

def consent_node(state: AgentState):
    print("\n🟦 [STEP 4] CONSENT NODE EXECUTED")

    policy = state.get("policy_decision")
    if not policy or policy.get("status") != "RESTRICTED":
        print("ℹ️ Consent not required")
        return {}

    messages = state.get("messages", [])

    for msg in reversed(messages):
        text = msg.content.lower() if hasattr(msg, "content") else str(msg).lower()

        if text in ["yes", "ok", "continue", "proceed"]:
            print("✅ User consent GIVEN")
            return {
                "user_consent": True,
                "awaiting_consent": False
            }

        if text in ["no", "stop", "cancel"]:
            print("❌ User consent DENIED")
            return {
                "user_consent": False,
                "awaiting_consent": False
            }

    print("⏸ Awaiting explicit consent")
    return {"awaiting_consent": True}
