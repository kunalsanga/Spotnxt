from agents.state import AgentState

async def infer_business_type_node(state: AgentState):
    # Create new state dict
    new_state = dict(state)
    
    creatives = new_state.get("creatives", [])
    campaigns = new_state.get("meta_ads_data", [])

    # Logic to determine Business Type
    biz_type = "GENERAL"
    for campaign in campaigns:
        obj = (campaign.get("objective") or "").lower()
        if "purchase" in obj or "shopping" in obj:
            biz_type = "D2C"  # Use PAS/AIDA
        elif "lead" in obj:
            biz_type = "B2B"  # Use Problem/Solution

    # Tag every creative with the business context
    for c in creatives:
        c["business_type"] = biz_type
        # Assign framework based on biz_type
        if biz_type == "D2C":
            c["framework"] = "AIDA"
        elif biz_type == "B2B":
            c["framework"] = "PAS"
        else:
            c["framework"] = "UGC"

    # Update new state
    new_state["creatives"] = creatives
    new_state["business_context"] = {"business_type": biz_type}
    
    return new_state