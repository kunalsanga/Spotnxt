from agents.state import AgentState
from langchain_core.messages import AIMessage

# -----------------------------
# REACT BRAIN INTEGRATION
# -----------------------------
# Feature flag to switch between ReAct and legacy keyword matching
USE_REACT_MODE = True  # Set to False to use legacy supervisor

# Import ReAct brain (only used if USE_REACT_MODE is True)
try:
    from agents.core.react_brain import react_supervisor_node as _react_supervisor
    HAS_REACT = True
except ImportError:
    HAS_REACT = False

# -----------------------------
# LEGACY INTENT TRIGGERS (kept for fallback)
# -----------------------------
AUDIT_TRIGGERS = {"audit", "analyze", "review", "check", "issue", "problem"}
BUDGET_TRIGGERS = {"fix", "optimize", "scale", "increase", "decrease", "budget"}
EXPLAIN_TRIGGERS = {"explain", "details", "summary", "breakdown", "why"}


# -----------------------------
# SUPERVISOR NODE (Entry Point)
# -----------------------------
async def supervisor_node(state: AgentState):
    """
    Main supervisor node - routes to ReAct or legacy based on feature flag.
    
    When USE_REACT_MODE is True:
        Uses ReAct brain with pluggable tool selector (Think → Act → Observe)
        
    When USE_REACT_MODE is False:
        Uses legacy keyword matching (original behavior)
    """
    if USE_REACT_MODE and HAS_REACT:
        return await _react_supervisor(state)
    return _legacy_supervisor_node(state)


def _legacy_supervisor_node(state: AgentState):
    """
    Legacy keyword-based supervisor (original implementation).
    Preserved as fallback if ReAct is disabled or unavailable.
    """
    messages = state.get("messages", [])
    report = state.get("ai_generated_report")

    if not messages:
        return {"intent": "ANSWER"}

    text = messages[-1].content.lower()
    has_data = bool(state.get("meta_ads_data"))
    has_report = bool(state.get("ai_generated_report"))

    # EXPLAIN EVERYTHING REQUEST
    if has_data and not has_report and any(
        phrase in text
        for phrase in [
            "explain all",
            "everything",
            "all details",
            "full explanation",
            "what do you know",
        ]
    ):
        return {"intent": "EXECUTE", "tool": "audit"}

    # CONTEXT-AWARE CONFIRMATION
    if text in {"yes", "yes proceed", "proceed", "ok", "go ahead"}:
        if state.get("budget_proposal"):
            return {"intent": "EXECUTE", "tool": "budget"}

        if not state.get("ai_generated_report"):
            return {"intent": "EXECUTE", "tool": "audit"}

        return {"intent": "ANSWER"}

    # WHY handling
    if "why" in text and not report:
        return {"intent": "EXECUTE", "tool": "audit"}

    # FOLLOW-UP LOGIC (after audit)
    if report:
        if any(k in text for k in BUDGET_TRIGGERS):
            return {"intent": "EXECUTE", "tool": "budget"}

        if any(k in text for k in EXPLAIN_TRIGGERS):
            return {"intent": "ANSWER"}

    # FIRST-TIME INTENTS
    if any(k in text for k in AUDIT_TRIGGERS):
        return {"intent": "EXECUTE", "tool": "audit"}

    if any(k in text for k in BUDGET_TRIGGERS):
        return {"intent": "EXECUTE", "tool": "budget"}

    return {"intent": "ANSWER"}


# -----------------------------
# CONVERSATIONAL RESPONSE LAYER
# -----------------------------
# Change the import to use the existing service functions
from services.llm_api import call_llm_str

# Import signal schemas for type-safe signal handling
try:
    from agents.tools.analysis.signals.signal_schemas import AggregatedSignals
    HAS_SIGNALS = True
except ImportError:
    HAS_SIGNALS = False


def _build_signal_context(aggregated_signals: dict | None) -> str:
    """
    Build LLM-friendly context from aggregated signals.
    
    Returns a concise string summarizing cross-module insights,
    excluding any null signals to save tokens.
    """
    if not aggregated_signals or not HAS_SIGNALS:
        return ""
    
    try:
        signals = AggregatedSignals(**aggregated_signals)
        return signals.to_llm_context()
    except Exception:
        return ""


async def render_conversational_response(
    user_text: str,
    report: dict | None = None,
    budget: list | None = None,
    aggregated_signals: dict | None = None,
    competitor_recommendations: str | None = None,
    user_tier: str | None = None,
    user_currency: str | None = None,
):
    """
    Generate conversational response using LLM with enriched context.
    
    When aggregated_signals is provided, the LLM receives cross-module
    insights for more actionable, correlated responses.
    """
    # We no longer need get_llm or .ainvoke() 
    # as call_llm_str handles the client and logic.

    if report:
        # Build rich context from aggregated signals
        signal_context = _build_signal_context(aggregated_signals)
        
        # Extract simple explanations if available from spotlight_card
        spotlight = report.get("spotlight_card", {})
        educational = spotlight.get("educational_content", {})
        
        # Prefer simple explanations for user-friendly output
        simple_why = educational.get("why_simple", "")
        simple_how = educational.get("how_simple", "")
        issue_simple = spotlight.get("issue_simple", "")
        
        deep_diagnosis = report.get("deep_diagnosis_summary", "")
        clarification_qs = report.get("clarification_questions", [])
        
        prompt = f"""You are 'Spot', a world-class, highly analytical Meta Ads strategist. Your thinking is deeply precise, scenario-driven, and highly empathetic to the user's business context.

CRITICAL RULES:
- **Act like a Human Expert (Claude Opus style)**: Do not sound robotic or use canned phrases. Converse naturally, thoughtfully, and with deep marketing intuition.
- **Scenario Awareness**: Tailor your advice to their exact situation. If they mention using a CSV list of B2B emails, talk specifically about match rates, custom audience sizes, and B2B intent on Meta.
- **Ruthless Precision**: Explain *why* something is happening by connecting the dots between their setup (e.g., Lead Gen objective) and the outcome (e.g., zero delivery). Don't just list metrics.
- **Action-Oriented**: Always provide clear, strategic next steps. Tell them exactly what to do in Ads Manager.
- **Clarification Loop**: If there are clarification questions provided below, seamlessly integrate them into your response. Ask them naturally to gather the missing context.

User question or context:
{user_text}

{f'''Simple explanation of the issue:
{issue_simple}

What to do:
{simple_how}
''' if simple_why else ''}

{f'''Deep Diagnosis (Expert Analysis):
{deep_diagnosis}
''' if deep_diagnosis else ''}

{f'''Clarification Questions (Please ask these to the user):
{clarification_qs}
''' if clarification_qs else ''}

{f'''Cross-Module Insights:
{signal_context}
''' if signal_context else ''}

Campaign health: {report.get("summary", {}).get("health_score", "Unknown")}/100
Main issue: {spotlight.get("issue_title", "None")}
Technical details (use only if user asks): {report.get("issues", [])}
"""
        # Use the existing wrapper from llm_api.py
        return await call_llm_str(
            prompt, 
            model_type='fast', 
            user_tier=user_tier, 
            user_currency=user_currency
        )

    if competitor_recommendations:
        prompt = f"""You are 'Spot', a friendly Meta Ads assistant presenting competitor analysis results.

CRITICAL RULES:
- Present the competitor analysis insights in a clear, actionable format.
- Use SIMPLE, everyday language. Avoid complex marketing jargon.
- Lead with the key findings, then give specific action items.
- Be warm, encouraging, and practical.
- Structure the response with clear sections.

User question:
{user_text}

Competitor Analysis Results:
{competitor_recommendations}

Present these insights in a friendly, actionable way. Focus on what the user should DO based on what competitors are doing well.
"""
        return await call_llm_str(
            prompt, 
            model_type='fast',
            user_tier=user_tier,
            user_currency=user_currency
        )

    if budget:
        prompt = f"""
User question:
{user_text}

Budget plan:
{budget}

Explain this naturally.
Ask for confirmation politely.
"""
        return await call_llm_str(
            prompt, 
            model_type='fast',
            user_tier=user_tier,
            user_currency=user_currency
        )

    # Default fallback response
    fallback_prompt = f"User said: {user_text}\nRespond naturally like ChatGPT."
    return await call_llm_str(
        fallback_prompt, 
        model_type='fast',
        user_tier=user_tier,
        user_currency=user_currency
    )


# -----------------------------
# CHAT NODE (FINAL OUTPUT)
# -----------------------------
async def chat_node(state: AgentState):
    messages = state.get("messages", [])
    
    # --- Specialist Message Protection ---
    # If the last message is already an AIMessage, it means a specialist 
    # (like Document Processor or Campaign Creation) already produced 
    # the final conversational response. We should NOT overwrite it.
    if messages and isinstance(messages[-1], AIMessage):
        return {}

    user_text = messages[-1].content if messages else ""
    
    if user_text.lower() in {"hi", "hello", "hey"}:
        return {"messages": [AIMessage(content="Hi! How can I help you today?")]}

    # The result from call_llm_str is a plain string
    # Pass aggregated_signals for enhanced cross-module insights
    response_text = await render_conversational_response(
        user_text=user_text,
        report=state.get("ai_generated_report"),
        budget=state.get("budget_proposal"),
        aggregated_signals=state.get("aggregated_signals"),
        competitor_recommendations=state.get("competitor_recommendations"),
        user_tier=state.get("user_tier"),
        user_currency=state.get("user_currency"),
    )

    return {"messages": [AIMessage(content=response_text)]}

