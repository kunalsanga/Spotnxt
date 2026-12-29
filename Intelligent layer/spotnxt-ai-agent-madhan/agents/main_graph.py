# agents/main_graph.py
"""
Main Agent Graph with Multi-Iteration ReAct Loop

This graph implements the full ReAct pattern:
1. Supervisor (Think) → Select action
2. Specialist (Act) → Execute tool (audit, budget, creative)
3. React Observer (Observe) → Analyze results, queue follow-ups
4. Loop back or respond

Flow:
    supervisor → route_supervisor:
        - audit → audit_specialist → react_observe → route_react:
            - should_continue → supervisor (loop)
            - done → chat_response → END
        - budget → budget_specialist → react_observe → route_react
        - creative → creative_specialist → react_observe → route_react
        - answer → chat_response → END
"""

from langgraph.graph import StateGraph, END
from langgraph.checkpoint.memory import MemorySaver
import logging

graph_logger = logging.getLogger(__name__)

# --- STATE ---
from agents.state import AgentState
from agents.core.main_brain import supervisor_node, chat_node
from agents.subgraphs.audit import audit_workflow
from agents.subgraphs.budget import budget_workflow

# --- ReAct Observer ---
try:
    from agents.core.react_brain import react_observe_node
    HAS_REACT_OBSERVER = True
except ImportError:
    HAS_REACT_OBSERVER = False

# --- Creative Analysis (for deep creative follow-up) ---
try:
    from agents.tools.analysis.creative_analysis.deep_creative_analysis import deep_creative_analysis_node
    HAS_CREATIVE_SPECIALIST = True
except ImportError:
    HAS_CREATIVE_SPECIALIST = False

# --- Competitor Analysis ---
try:
    from agents.subgraphs.competitor import competitor_specialist_node
    HAS_COMPETITOR_SPECIALIST = True
    graph_logger.info(f"✅ Competitor specialist imported successfully")
except ImportError as e:
    HAS_COMPETITOR_SPECIALIST = False
    graph_logger.warning(f"⚠️ Competitor specialist import failed: {e}")

# --- Campaign Creation ---
try:
    from agents.subgraphs.campaign_creation import campaign_creation_node
    HAS_CAMPAIGN_CREATION = True
except ImportError:
    HAS_CAMPAIGN_CREATION = False

# --- Document Processor ---
try:
    from agents.subgraphs.document_processor import document_processor_node
    HAS_DOCUMENT_PROCESSOR = True
    graph_logger.info("✅ Document processor imported successfully")
except ImportError as e:
    HAS_DOCUMENT_PROCESSOR = False
    graph_logger.warning(f"⚠️ Document processor import failed: {e}")


def create_master_graph():
    """
    Constructs the main state machine for the AI Agent with ReAct loop.
    
    Node Flow:
        supervisor → route based on intent/tool
        specialists → execute domain-specific workflows  
        react_observe → analyze results for follow-ups
        chat_response → generate final response
    """
    workflow = StateGraph(AgentState)

    # --- 1. DEFINE NODES ---
    workflow.add_node("supervisor", supervisor_node)
    workflow.add_node("chat_response", chat_node)
    workflow.add_node("audit_specialist", audit_workflow)
    workflow.add_node("budget_specialist", budget_workflow)
    
    # Add ReAct observe node if available
    if HAS_REACT_OBSERVER:
        workflow.add_node("react_observe", react_observe_node)
    
    # Add creative specialist if available
    if HAS_CREATIVE_SPECIALIST:
        workflow.add_node("creative_specialist", deep_creative_analysis_node)
    
    # Add competitor specialist if available
    if HAS_COMPETITOR_SPECIALIST:
        workflow.add_node("competitor_specialist", competitor_specialist_node)
        graph_logger.info("✅ competitor_specialist node added to graph")

    # Add campaign creation specialist if available
    if HAS_CAMPAIGN_CREATION:
        workflow.add_node("campaign_creation_specialist", campaign_creation_node)

    # Add document processor if available
    if HAS_DOCUMENT_PROCESSOR:
        workflow.add_node("document_processor_specialist", document_processor_node)
        graph_logger.info("✅ document_processor_specialist node added to graph")

    # --- 2. DEFINE EDGES & ROUTING ---
    workflow.set_entry_point("supervisor")

    def route_supervisor(state: AgentState):
        """
        Decision logic for the supervisor to route to specialists or respond directly.
        """
        intent = state.get("intent")
        tool = state.get("tool")
        
        graph_logger.info(f"🔀 ROUTE_SUPERVISOR: intent='{intent}', tool='{tool}'")
        graph_logger.info(f"🔀 HAS_COMPETITOR_SPECIALIST={HAS_COMPETITOR_SPECIALIST}")

        if intent == "EXECUTE":
            if tool == "audit":
                graph_logger.info(f"🔀 → Routing to: audit_specialist")
                return "audit_specialist"
            if tool == "budget":
                graph_logger.info(f"🔀 → Routing to: budget_specialist")
                return "budget_specialist"
            if tool == "creative" and HAS_CREATIVE_SPECIALIST:
                graph_logger.info(f"🔀 → Routing to: creative_specialist")
                return "creative_specialist"
            if tool == "competitor" and HAS_COMPETITOR_SPECIALIST:
                graph_logger.info(f"🔀 → Routing to: competitor_specialist")
                return "competitor_specialist"
            if tool == "campaign_creation" and HAS_CAMPAIGN_CREATION:
                graph_logger.info(f"🔀 → Routing to: campaign_creation_specialist")
                return "campaign_creation_specialist"
            if tool == "document_processor" and HAS_DOCUMENT_PROCESSOR:
                graph_logger.info(f"🔀 → Routing to: document_processor_specialist")
                return "document_processor_specialist"
        
        # Default to chat for intent="ANSWER" or unrecognized patterns
        graph_logger.info(f"🔀 → Routing to: chat_response (default)")
        return "chat_response"

    # Route based on the supervisor's output
    workflow.add_conditional_edges("supervisor", route_supervisor)

    # --- 3. REACT OBSERVE ROUTING ---
    if HAS_REACT_OBSERVER:
        def route_react(state: AgentState):
            """
            After observation, decide whether to continue the ReAct loop or respond.
            """
            should_continue = state.get("should_continue_react", False)
            pending = state.get("pending_follow_ups", [])
            iteration = state.get("react_iteration", 0)
            
            # Safety: max iterations check
            if iteration >= 5:
                return "chat_response"
            
            if should_continue and pending:
                # Loop back to supervisor for next action
                return "supervisor"
            
            # Done with loop, generate response
            return "chat_response"
        
        # Route specialists through react_observe
        workflow.add_edge("audit_specialist", "react_observe")
        workflow.add_edge("budget_specialist", "react_observe")
        if HAS_CREATIVE_SPECIALIST:
            workflow.add_edge("creative_specialist", "react_observe")
        if HAS_COMPETITOR_SPECIALIST:
            workflow.add_edge("competitor_specialist", "react_observe")
        if HAS_CAMPAIGN_CREATION:
            workflow.add_edge("campaign_creation_specialist", END)
        if HAS_DOCUMENT_PROCESSOR:
            workflow.add_edge("document_processor_specialist", END)
        
        # React observe routes conditionally
        workflow.add_conditional_edges("react_observe", route_react)
    else:
        # No ReAct observer - direct to chat
        workflow.add_edge("audit_specialist", "chat_response")
        workflow.add_edge("budget_specialist", "chat_response")
        if HAS_CREATIVE_SPECIALIST:
            workflow.add_edge("creative_specialist", "chat_response")
        if HAS_COMPETITOR_SPECIALIST:
            workflow.add_edge("competitor_specialist", "chat_response")
        if HAS_CAMPAIGN_CREATION:
            workflow.add_edge("campaign_creation_specialist", END)
        if HAS_DOCUMENT_PROCESSOR:
            workflow.add_edge("document_processor_specialist", END)
    
    # --- 4. TERMINAL EDGE ---
    workflow.add_edge("chat_response", END)

    # --- 5. COMPILE ---
    return workflow.compile(checkpointer=MemorySaver())


# Initialize the global instance
master_graph = create_master_graph()