import logging
from langgraph.graph import StateGraph, END
from agents.state import AgentState

# --- 1. IMPORT CORE TOOLS ---
from agents.tools.analysis.general_analysis.ads_audit import ads_audit_node, fetch_demographics_node
from agents.tools.analysis.general_analysis.metric_analyzer import metric_analyzer_node
from agents.tools.analysis.general_analysis.trend_analysis import trend_analysis_node
from agents.tools.analysis.general_analysis.objective_classifier import classify_campaign_objective_node

# --- DEEP AUDIT REWORK (v2) NODES ---
from agents.tools.analysis.general_analysis.config_extractor import extract_config_node
from agents.tools.analysis.general_analysis.structural_audit import structural_audit_node
from agents.tools.analysis.general_analysis.deep_diagnosis import deep_diagnosis_node
from agents.tools.analysis.general_analysis.clarification_handler import clarification_check_node

from agents.tools.analysis.general_analysis.insights_generator import generate_audit_insights_node
from agents.tools.analysis.general_analysis.pixel_audit import pixel_audit_node

# --- 1b. IMPORT SENTIMENT ANALYSIS ---
from agents.tools.analysis.sentiment_analysis.sentiment_audit import sentiment_audit_node

# --- 1c. IMPORT GOOGLE SPECIFIC NODES ---
from agents.tools.analysis.general_analysis.quality_score_audit import quality_score_audit_node
from agents.tools.analysis.general_analysis.search_term_audit import search_term_audit_node

# --- 2. IMPORT CREATIVE SUITE (UPDATED) ---
from agents.tools.analysis.general_analysis.ads_creative_fetch import fetch_ads_with_creatives_node

# NEW: The Extract -> Visual Analyze -> Score Pipeline
from agents.tools.analysis.creative_analysis.creative_extractor import extract_creatives_node
from services.meta.creative_executor import run_creative_analysis  # The S3/Vision Executor
from agents.tools.analysis.creative_analysis.creative_scoring import creative_scoring_node
from agents.tools.analysis.creative_analysis.landing_page_consistency import landing_page_consistency_node

# Existing Audit (Text Recommendations)
from agents.tools.analysis.creative_analysis.creative_audit import creative_audit_node

# --- 3. IMPORT AUDIT FLOW LOGGER ---
from utils.audit_logger import get_audit_logger, create_audit_logger

logger = logging.getLogger(__name__)

# --- 4. MEMORY SETUP ---
try:
    from agents.tools.analysis.general_analysis.learning_retrieval import consult_long_term_memory
    HAS_MEMORY = True
except ImportError:
    logger.warning("⚠️ [GRAPH] 'learning_retrieval' module not found. Memory disabled.")
    HAS_MEMORY = False

async def consult_memory_node(state: AgentState):
    """
    Node to check if we have seen similar issues in the past.
    """
    audit_logger = get_audit_logger()
    diagnostics = state.get("objective_aware_issues", [])
    
    if audit_logger:
        audit_logger.log_node_start(
            node_name="consult_memory",
            file_name="audit.py",
            input_data={"diagnostics_count": len(diagnostics)}
        )
    
    logger.info("--- 🧠 [DEBUG] Node: Consult Memory ---")
    
    if not HAS_MEMORY:
        if audit_logger:
            audit_logger.log_node_complete(node_name="consult_memory", success=True)
        return {"past_learnings": "Memory module not active."}
    
    context = diagnostics[0].get('issue') if diagnostics else "General audit"
    
    try:
        if hasattr(consult_long_term_memory, 'ainvoke'):
            past = await consult_long_term_memory.ainvoke({"problem_context": context})
        else:
            past = "Memory Interface Error"
        
        if audit_logger:
            audit_logger.log_node_complete(node_name="consult_memory", success=True)
        
        return {"past_learnings": past}
        
    except Exception as e:
        logger.error(f"❌ [DEBUG] Memory lookup failed: {e}")
        return {"past_learnings": "No past learnings available."}

# --- 4. DEFINE THE GRAPH ---
def create_granular_audit_graph():
    logger.info("--- 🏗️ [DEBUG] Building Granular Audit Graph ---")
    
    workflow = StateGraph(AgentState)

    # --- A. Add Nodes ---
    logger.info("   + Adding Node: fetch_data")
    workflow.add_node("fetch_data", ads_audit_node)
    
    logger.info("   + Adding Node: fetch_demographics")
    workflow.add_node("fetch_demographics", fetch_demographics_node)
    
    logger.info("   + Adding Node: analyze_metrics")
    workflow.add_node("analyze_metrics", metric_analyzer_node)
    
    logger.info("   + Adding Node: analyze_trends")
    workflow.add_node("analyze_trends", trend_analysis_node)
    
    logger.info("   + Adding Node: classify_objective")
    workflow.add_node("classify_objective", classify_campaign_objective_node)
    
    logger.info("   + Adding Node: extract_config")
    workflow.add_node("extract_config", extract_config_node)
    
    logger.info("   + Adding Node: structural_audit")
    workflow.add_node("structural_audit", structural_audit_node)
    
    # --- CREATIVE PIPELINE NODES ---
    logger.info("   + Adding Node: fetch_creatives (Raw Data)")
    workflow.add_node("fetch_creatives", fetch_ads_with_creatives_node) 
    
    logger.info("   + Adding Node: extract_creatives (Data Cleaning)")
    workflow.add_node("extract_creatives", extract_creatives_node)
    
    logger.info("   + Adding Node: analyze_visuals (S3 Upload + AI Vision)")
    workflow.add_node("analyze_visuals", run_creative_analysis)

    logger.info("   + Adding Node: landing_page_consistency (Web Consistency Check)")
    workflow.add_node("landing_page_consistency", landing_page_consistency_node)
    
    logger.info("   + Adding Node: score_creatives (Hybrid Scoring)")
    workflow.add_node("score_creatives", creative_scoring_node)
    
    logger.info("   + Adding Node: audit_creatives (Final Recommendations)")
    workflow.add_node("audit_creatives", creative_audit_node)
    # -------------------------------
    
    logger.info("   + Adding Node: fetch_pixel_data")
    workflow.add_node("fetch_pixel_data", pixel_audit_node)
    
    logger.info("   + Adding Node: fetch_sentiment")
    workflow.add_node("fetch_sentiment", sentiment_audit_node)

    logger.info("   + Adding Node: google_quality_score")
    workflow.add_node("google_quality_score", quality_score_audit_node)
    
    logger.info("   + Adding Node: google_search_terms")
    workflow.add_node("google_search_terms", search_term_audit_node)

    logger.info("   + Adding Node: deep_diagnosis (replaces rules_engine)")
    workflow.add_node("deep_diagnosis", deep_diagnosis_node)
    
    logger.info("   + Adding Node: clarification_check")
    workflow.add_node("clarification_check", clarification_check_node)
    
    logger.info("   + Adding Node: consult_memory")
    workflow.add_node("consult_memory", consult_memory_node)
    
    logger.info("   + Adding Node: compile_report")
    workflow.add_node("compile_report", generate_audit_insights_node)
    
    # --- Pixel Audit Node ---
    '''logger.info("   + Adding Node: fetch_pixel_data")
    workflow.add_node("fetch_pixel_data", pixel_audit_node)
    
    # --- Sentiment Analysis Node ---
    logger.info("   + Adding Node: fetch_sentiment (Deep Sentiment Analysis)")
    workflow.add_node("fetch_sentiment", sentiment_audit_node)'''

    # --- B. Define Edges ---
    # 1. Start -> Metrics Flow
    workflow.set_entry_point("fetch_data")
    
    # 2. Sequential Analysis Flow
    workflow.add_edge("fetch_data", "fetch_demographics")
    workflow.add_edge("fetch_demographics", "extract_config")        # NEW
    workflow.add_edge("extract_config", "analyze_metrics")
    workflow.add_edge("analyze_metrics", "analyze_trends")
    workflow.add_edge("analyze_trends", "classify_objective")
    workflow.add_edge("classify_objective", "structural_audit")      # NEW
    
    # 3. 🔥 Creative Pipeline Branch
    workflow.add_edge("structural_audit", "fetch_creatives")
    workflow.add_edge("fetch_creatives", "extract_creatives")      # Extract & prepare creatives
    workflow.add_edge("extract_creatives", "analyze_visuals")      # Upload to S3 + AI Vision
    workflow.add_edge("analyze_visuals", "landing_page_consistency") # Check LP Consistency
    workflow.add_edge("landing_page_consistency", "score_creatives") # Hybrid scoring
    workflow.add_edge("score_creatives", "audit_creatives")        # Final recommendations
    
    # 4. Resume General Flow
    workflow.add_edge("audit_creatives", "fetch_pixel_data")
    workflow.add_edge("fetch_pixel_data", "fetch_sentiment")
    
    # 4a. Platform Specific Branching (Google nodes return {} if not Google)
    workflow.add_edge("fetch_sentiment", "google_quality_score")
    workflow.add_edge("google_quality_score", "google_search_terms")
    workflow.add_edge("google_search_terms", "deep_diagnosis")           # REPLACES run_diagnostics
    
    workflow.add_edge("deep_diagnosis", "clarification_check")       # NEW
    workflow.add_edge("clarification_check", "consult_memory")
    workflow.add_edge("consult_memory", "compile_report")
    workflow.add_edge("compile_report", END)

    logger.info("--- ✅ [DEBUG] Audit Graph Compiled Successfully ---")
    return workflow.compile()

# Instantiate the graph
audit_workflow = create_granular_audit_graph()