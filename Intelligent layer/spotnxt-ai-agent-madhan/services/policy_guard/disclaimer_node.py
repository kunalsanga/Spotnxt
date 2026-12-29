# services/policy_guard/disclaimer_node.py

from agents.state import AgentState


def disclaimer_node(state: AgentState):
    print("\n🟡 [STEP 3] DISCLAIMER NODE EXECUTED")

    # Log state keys at entry
    print("📦 State keys at entry:", list(state.keys()))

    policy = state.get("policy_decision")
    disclaimer = state.get("disclaimer")

    print("🔎 Policy decision:", policy)
    print("📢 Disclaimer present:", bool(disclaimer))

    # Condition: Restricted + disclaimer available
    if policy and policy.get("status") == "RESTRICTED":
        if disclaimer:
            print("✅ RESTRICTED policy → disclaimer forwarded")
            return {"disclaimer": disclaimer}
        else:
            print("⚠️ RESTRICTED policy but NO disclaimer found")

    else:
        print("ℹ️ Policy not restricted → disclaimer skipped")

    print("⏭ Disclaimer node returning no updates")
    return {}
