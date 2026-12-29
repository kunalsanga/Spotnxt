# agents/state.py
from typing import TypedDict, Annotated, List, Dict, Any, Optional
from langgraph.graph.message import add_messages
from langchain_core.messages import BaseMessage

class AgentState(TypedDict, total=False):
    # --- Chat ---
    messages: Annotated[List[BaseMessage], add_messages]

    # --- User Context ---
    user_id: str | int
    ad_account_id: str
    task_id: Optional[str]  # ✅ CRITICAL: Needed for creative asset DB records
    conversation_id: Optional[int]  # Thread ID for chat history
    user_tier: Optional[str]        # 'STARTER', 'GROWTH', 'ENTERPRISE'
    user_currency: Optional[str]    # 'INR', 'USD'
    tier_capabilities: Optional[Dict[str, Any]] # Extracted from plan_service
    
    # --- Account Details ---
    ad_account_currency: Optional[str]
    ad_account_timezone: Optional[str]
    
    # --- Brand Intelligence ---
    brand_profile: Optional[Dict[str, Any]]

    # --- SUPERVISOR OUTPUT (🔥 THIS WAS MISSING 🔥) ---
    intent: str                 # ANSWER | EXECUTE | ASK_CLARIFICATION
    tool: Optional[str]         # audit | budget
    question: Optional[str]

    # --- Analysis Data ---
    meta_ads_data: List[Dict[str, Any]]
    # 🔥 YOU MUST HAVE THIS LINE:
    creatives: List[Dict[str, Any]]
    objective_analysis: List[Dict[str, Any]]
    objective_aware_issues: List[Dict[str, Any]]
    
    trend_analysis_results: Dict[str, Any]
    campaign_overview_table: List[Dict[str, Any]]
    root_cause_analysis: List[Any]

    # --- Pixel Audit Data ---
    pixel_data: Dict[str, Any]

    # --- Sentiment Analysis Data ---
    sentiment_data: Dict[str, Any]

    # --- Demographic Data ---
    audience_demographics: Dict[str, Any]           # Nested DB format
    audience_demographics_list: List[Dict[str, Any]] # Flattened list for Signals
    audience_demographics_raw: Dict[str, Any]        # Pre-fetched from fetch_full_account_data


    # --- Final Outputs ---
    ai_generated_report: Dict[str, Any]
    budget_proposal: List[Dict[str, Any]]

    # --- Signal Aggregation ---
    # Structured signals from each module for efficient LLM context
    aggregated_signals: Dict[str, Any]

    # --- Deep Audit Diagnosis ---
    # Per-entity diagnosis with root cause chains and auto-fix payloads
    deep_diagnosis: Optional[Dict[str, Any]]

    # --- Memory / Config ---
    past_learnings: str
    config: Dict[str, Any]

    #mode 
    mode: Optional[str]
    
    # Audit granularity level: "campaign" | "ad_set" | "ad"
    # Auto-detected from meta_ads_data structure
    audit_level: Optional[str]

    # --- ReAct Multi-Iteration State ---
    # Tracks the Think → Act → Observe loop iterations
    react_iteration: int                      # Current iteration count (starts at 0)
    react_history: List[Dict[str, Any]]       # Log of Think→Act→Observe per iteration
    pending_follow_ups: List[str]             # Queue of follow-up actions to execute
    final_observations: Dict[str, Any]        # Accumulated observations for response
    should_continue_react: bool               # Whether to continue the ReAct loop
    react_observations: List[str]             # Human-readable observations from each iteration
    addressed_patterns: List[str]             # Patterns that have been addressed (prevents loops)
    
    # --- Deep Creative Analysis (ReAct follow-up) ---
    deep_creative_analysis: Dict[str, Any]    # Detailed creative analysis from follow-up 

    # --- Competitor Analysis ---
    competitor_recommendations: Optional[str]         # LLM-generated competitor optimization recommendations
    competitor_search_term: Optional[str]             # Detected industry/search term used
    competitor_error: Optional[str]                   # Error message if competitor analysis fails

    # --- Campaign Creation Mode ---
    # Tracks the multi-step gather loop for creating a new campaign via the agent
    campaign_creation_mode: Optional[bool]            # True while gathering campaign params
    campaign_creation_step: Optional[str]             # current step: product_link|goal|audience|budget|location|creative|review
    pending_campaign_params: Optional[Dict[str, Any]] # Params gathered so far
    generated_campaign: Optional[Dict[str, Any]]      # AI-generated campaign preview (shown in sidebar)
    campaign_publish_result: Optional[Dict[str, Any]] # Result of the publish call

    # --- Document Upload Context ---
    # Populated when a user uploads a file (PDF/CSV/DOCX/XLSX/TXT/JSON)
    uploaded_document_text: Optional[str]          # Unified raw_text from ParsedDocument
    uploaded_document_metadata: Optional[Dict[str, Any]]  # filename, file_type, row_count, etc.
    document_understanding: Optional[Dict[str, Any]]      # DocumentUnderstanding serialized
    document_awaiting_verification: Optional[bool]         # True = waiting for user approval
    document_verified_by_user: Optional[bool]              # None=pending, True=approved, False=rejected
    
    # --- Image Upload Context ---
    uploaded_image_b64: Optional[str]              # Base64 string of the uploaded image

    # --- Deep Audit: Full Configuration Data (Rework v2) ---
    campaign_configurations: List[Dict[str, Any]]     # Parsed targeting, placements, forms, schedules
    structural_issues: List[Dict[str, Any]]           # Config-level problems (overlap, mismatch, etc.)
    account_budget_info: Dict[str, Any]               # Account billing status, spend cap, payment method

    # --- Deep Audit: LLM-Powered Diagnosis (Rework v2) ---
    deep_diagnosis: Dict[str, Any]                    # LLM root-cause analysis with ALL data
    clarification_needed: Optional[bool]              # Whether agent needs to ask user questions
    clarification_questions: List[str]                 # Questions for the user
    user_clarification_answers: Optional[Dict[str, Any]]  # User's answers (for re-run)

