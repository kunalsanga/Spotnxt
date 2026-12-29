import logging
from langgraph.graph import StateGraph, END
from agents.state import AgentState

# --- 1. IMPORT CORE TOOLS ---
from agents.tools.analysis.general_analysis.meta_ads_audit import meta_ads_audit_node, fetch_demographics_node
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

# --- 2. IMPORT CREATIVE SUITE (UPDATED) ---
from agents.tools.analysis.general_analysis.meta_ads_creative_fetch import fetch_ads_with_creatives_node

# NEW: The Extract -> Visual Analyze -> Score Pipeline
from agents.tools.analysis.creative_analysis.creative_extractor import extract_creatives_node
from services.meta.creative_executor import run_creative_analysis  # The S3/Vision Executor
from agents.tools.analysis.creative_analysis.creative_scoring import creative_scoring_node
from agents.tools.analysis.creative_analysis.landing_page_consistency import landing_page_consistency_node

# Existing Audit (Text Recommendations)
from agents.tools.analysis.creative_analysis.creative_audit import creative_audit_node

# --- 3. IMPORT AUDIT FLOW LOGGER ---
from utils.audit_logger import get_audit_logger, create_audit_logger

# --- 3b. IMPORT DEEP DIAGNOSIS ENGINE ---
from services.meta.deep_audit_engine import run_deep_diagnosis

logger = logging.getLogger(__name__)

# --- 4. MEMORY SETUP ---
try:
    from agents.tools.analysis.general_analysis.learning_retrieval import consult_long_term_memory
    HAS_MEMORY = True
except ImportError:
    logger.warning("⚠️ [GRAPH] 'learning_retrieval' module not found. Memory disabled.")
    HAS_MEMORY = False

import asyncio
from functools import wraps

# --- SUBSCRIPTION TIER WRAPPERS ---
# Starter users get a simplified, cheaper audit.
def skip_if_starter(func, default_return_key, default_return_value):
    @wraps(func)
    async def wrapper(state: AgentState, *args, **kwargs):
        if state.get("user_tier") == "STARTER":
            logger.info(f"⏭️ [ROUTING] Skipping {func.__name__} for STARTER tier.")
            return {default_return_key: default_return_value}
        return await func(state, *args, **kwargs) if asyncio.iscoroutinefunction(func) else func(state, *args, **kwargs)
    return wrapper

import asyncio
from functools import wraps

async def consult_memory_node(state: AgentState):
    """
    Node to check if we have seen similar issues in the past.
    """
    if state.get("user_tier") == "STARTER":
        logger.info("⏭️ [ROUTING] Skipping consult_memory_node for STARTER tier.")
        return {"past_learnings": "Not available on Starter plan."}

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


# --- DEEP DIAGNOSIS NODE ---
async def deep_diagnosis_node(state: AgentState):
    """
    Runs per-entity deep diagnosis after the main audit report is compiled.
    Analyzes every campaign, adset, and ad individually for granular issues
    with root cause chains and auto-fix payloads.
    """
    logger.info("--- 🔬 [DEEP DIAGNOSIS] Starting per-entity diagnosis ---")
    
    audit_logger = get_audit_logger()
    if audit_logger:
        audit_logger.log_node_start(
            node_name="deep_diagnosis",
            file_name="audit.py",
            input_data={"has_campaigns": bool(state.get("meta_ads_data"))}
        )
    
    campaigns = state.get("meta_ads_data", [])
    objective_analysis = state.get("objective_analysis", [])
    currency_code = state.get("ad_account_currency", "USD")
    
    if not campaigns:
        logger.warning("[DEEP DIAGNOSIS] No campaigns to diagnose")
        return {"deep_diagnosis": None}
    
    try:
        diagnosis = run_deep_diagnosis(
            campaigns=campaigns,
            objective_analysis=objective_analysis,
            currency_code=currency_code,
        )
        
        summary = diagnosis.get("summary", {})
        logger.info(
            f"[DEEP DIAGNOSIS] Complete: {summary.get('total_entities', 0)} entities, "
            f"{summary.get('critical_count', 0)} critical, "
            f"{summary.get('warning_count', 0)} warnings, "
            f"{summary.get('auto_fix_count', 0)} auto-fixes available"
        )
        
        # Inject deep diagnosis into the ai_generated_report
        report = state.get("ai_generated_report", {})
        if report:
            report["deep_diagnosis"] = {
                "campaign_diagnoses": diagnosis.get("campaign_diagnoses", []),
                "adset_diagnoses": diagnosis.get("adset_diagnoses", []),
                "ad_diagnoses": diagnosis.get("ad_diagnoses", []),
                "summary": summary,
                "auto_fixes": diagnosis.get("auto_fixes", []),
            }
        
        if audit_logger:
            audit_logger.log_node_complete(
                node_name="deep_diagnosis",
                output_data={
                    "total_entities": summary.get("total_entities", 0),
                    "critical_count": summary.get("critical_count", 0),
                    "auto_fix_count": summary.get("auto_fix_count", 0),
                },
                success=True,
            )
        
        return {
            "deep_diagnosis": diagnosis,
            "ai_generated_report": report,
        }
    
    except Exception as e:
        logger.error(f"[DEEP DIAGNOSIS] Failed: {e}", exc_info=True)
        if audit_logger:
            audit_logger.log_error("deep_diagnosis", str(e))
        return {"deep_diagnosis": None}


# --- 4. DEFINE THE GRAPH ---
def create_granular_audit_graph():
    logger.info("--- 🏗️ [DEBUG] Building Granular Audit Graph ---")
    
    workflow = StateGraph(AgentState)

    # --- A. Add Nodes ---
    logger.info("   + Adding Node: fetch_data")
    workflow.add_node("fetch_data", meta_ads_audit_node)
    
    logger.info("   + Adding Node: fetch_demographics")
    workflow.add_node("fetch_demographics", fetch_demographics_node)
    
    logger.info("   + Adding Node: analyze_metrics")
    workflow.add_node("analyze_metrics", metric_analyzer_node)
    
    logger.info("   + Adding Node: analyze_trends")
    # Starter tier skips deep trend analysis
    workflow.add_node("analyze_trends", skip_if_starter(trend_analysis_node, "trend_analysis", "Trend analysis not available on Starter plan."))
    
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
    # Starter tier skips sentiment analysis
    workflow.add_node("fetch_sentiment", skip_if_starter(sentiment_audit_node, "sentiment_analysis", "Sentiment analysis not available on Starter plan."))

    logger.info("   + Adding Node: clarification_check")
    workflow.add_node("clarification_check", clarification_check_node)
    
    logger.info("   + Adding Node: consult_memory")
    workflow.add_node("consult_memory", consult_memory_node)
    
    logger.info("   + Adding Node: compile_report")
    workflow.add_node("compile_report", generate_audit_insights_node)

    logger.info("   + Adding Node: deep_diagnosis")
    workflow.add_node("deep_diagnosis", deep_diagnosis_node)
    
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
    workflow.add_edge("fetch_sentiment", "clarification_check")       # Skip deep_diagnosis here since it moved to the end
    workflow.add_edge("clarification_check", "consult_memory")
    workflow.add_edge("consult_memory", "compile_report")

    # 5. 🔬 Deep Diagnosis (NEW — after compile_report, before END)
    workflow.add_edge("compile_report", "deep_diagnosis")
    workflow.add_edge("deep_diagnosis", END)

    logger.info("--- ✅ [DEBUG] Audit Graph Compiled Successfully ---")
    return workflow.compile()

# Instantiate the graph
audit_workflow = create_granular_audit_graph()