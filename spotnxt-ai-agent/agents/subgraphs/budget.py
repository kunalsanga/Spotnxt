# agents/subgraphs/budget.py
from langgraph.graph import StateGraph, END
from agents.state import AgentState

# Reuse the Fetcher from Audit! (Don't rewrite code)
from agents.tools.analysis.general_analysis.meta_ads_audit import meta_ads_audit_node
# Import the new Calculator
from agents.tools.budget.budget_reallocator import budget_reallocator_node

def create_budget_graph():
    workflow = StateGraph(AgentState)

    # Nodes
    workflow.add_node("fetch_data", meta_ads_audit_node)
    workflow.add_node("calculate_plan", budget_reallocator_node)

    # Edges
    workflow.set_entry_point("fetch_data")
    workflow.add_edge("fetch_data", "calculate_plan")
    workflow.add_edge("calculate_plan", END)

    return workflow.compile()

budget_workflow = create_budget_graph()