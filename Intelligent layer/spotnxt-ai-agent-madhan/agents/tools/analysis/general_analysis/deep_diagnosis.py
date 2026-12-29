# agents/tools/analysis/general_analysis/deep_diagnosis.py
"""
AUDIT REWORK v2 — Deep Diagnosis Node

Replaces the hardcoded rules engine. Uses an LLM to analyze the FULL 
campaign configuration, structural issues, performance metrics, and 
creative/pixel/sentiment signals to determine the true root cause of poor performance.
"""

import logging
import json
import os
from typing import Dict, Any, List
from langchain_core.messages import SystemMessage, HumanMessage
from langchain_openai import AzureChatOpenAI
from langchain_core.runnables import RunnableConfig
from agents.state import AgentState
from agents.utils import get_task_logger

try:
    from utils.audit_logger import get_audit_logger
except ImportError:
    def get_audit_logger(): return None

logger = logging.getLogger(__name__)

from langchain_openai import AzureChatOpenAI, ChatOpenAI

# Initialize LLM
try:
    api_key = os.getenv("AZURE_OPENAI_KEY_POWERFUL") or os.getenv("AZURE_OPENAI_KEY")
    azure_endpoint = os.getenv("AZURE_OPENAI_ENDPOINT_POWERFUL") or os.getenv("AZURE_OPENAI_ENDPOINT")
    api_version = os.getenv("AZURE_API_VERSION_POWERFUL") or os.getenv("AZURE_API_VERSION")
    deployment = os.getenv("AZURE_POWERFUL_MODEL_DEPLOYMENT")
    
    if azure_endpoint and "openai/v1" in azure_endpoint:
        llm = ChatOpenAI(
            model=deployment,
            api_key=api_key,
            base_url=azure_endpoint,
            temperature=0.2
        )
    else:
        llm = AzureChatOpenAI(
            azure_deployment=deployment,
            openai_api_version=api_version,
            azure_endpoint=azure_endpoint,
            api_key=api_key,
            temperature=0.2
        )
except Exception as e:
    logger.warning(f"⚠️ [DEEP DIAGNOSIS] Failed to init LLM: {e}")
    llm = None


async def _invoke_diagnosis_llm(context_payload: Dict[str, Any]) -> Dict[str, Any]:
    """Helper to invoke the LLM for deep diagnosis."""
    if not llm:
        return {"error": "LLM not initialized"}

    system_prompt = f"""
You are a world-class, Opus-level {context_payload.get('platform', 'meta').capitalize()} Ads strategist and diagnostician. Your thinking is highly precise, deeply analytical, and heavily scenario-driven. You do not just read metrics; you deconstruct the entire architectural setup of the ad account to understand *why* the data looks the way it does.

When diagnosing, apply rigorous first-principles thinking:
1. **Holistic Triangulation**: Cross-reference the campaign's structural configuration (objective, targeting, placements, budget type) against the actual delivery metrics and account-level status. 
2. **Activation vs. Performance**: Instantly distinguish if a problem is an activation bottleneck (e.g., paused entities, rejected ads, billing failures, zero impressions) versus a performance bottleneck (e.g., ad fatigue, poor CTR, audience saturation).
3. **Scenario Mapping**: Evaluate the user's setup against intended marketing outcomes. For example, if it's a B2B Lead Gen campaign using a CSV lookalike audience (like "US Agencies/Consultancies"), consider the nuances of that specific scenario (e.g., audience size, match rates, B2B intent on Meta).
4. **Ruthless Precision**: Avoid generic advice. If you say "Targeting is too narrow," prove it using the configuration payload. If you identify a mismatch (e.g., Traffic objective for a Lead Gen goal), explicitly state how Meta's algorithm is misinterpreting the goal.
5. **Human-Centric Clarification**: If the structural data is ambiguous, or if you need to know the *human intent* behind a configuration (e.g., "Did you upload a customer list to exclude them or target them?"), ask highly specific, context-aware questions.

OUTPUT FORMAT (JSON ONLY):
{{
    "overall_assessment": "A deeply analytical, 3-4 sentence expert summary of the account's true state. Write this like a senior consultant explaining the root reality to a CEO. No fluff.",
    "diagnosed_issues": [
        {{
            "issue": "Specific, descriptive title (e.g., 'Objective-Optimization Mismatch: Algorithm Chasing Low-Intent Clicks')",
            "campaign": "Name of the campaign this issue belongs to, or 'Account Level' if it applies to the whole account.",
            "root_cause": "The architectural or creative root cause deduced from the payload.",
            "evidence": "Specific data points triangulated from the payload.",
            "fix": "Exact, actionable steps to resolve in Ads Manager.",
            "impact": "Expected systemic shift if resolved.",
            "severity": "critical" | "warning" | "info"
        }}
    ],
    "questions_for_user": [
        "Insightful Question 1 (e.g., 'Your CSV audience only generated 108 impressions before pausing. Are you intentionally throttling the budget, or did delivery stall?')"
    ]
}}

Return ONLY valid JSON.
"""

    try:
        response = await llm.ainvoke([
            SystemMessage(content=system_prompt),
            HumanMessage(content=f"Analyze this Meta Ads context:\n\n{json.dumps(context_payload, indent=2)}")
        ])
        
        content = response.content.strip()
        if "```" in content:
            content = content.replace("```json", "").replace("```", "").strip()
            
        return json.loads(content)
        
    except Exception as e:
        logger.error(f"❌ [DEEP DIAGNOSIS] LLM Error: {e}")
        return {"status": "error", "error": str(e)}


async def deep_diagnosis_node(
    state: AgentState,
    config: RunnableConfig
) -> Dict[str, Any]:
    """
    Feeds all structured data to the LLM to generate the final diagnostic issues
    and follow-up questions. Replaces the old rules_engine_node.
    """
    audit_logger = get_audit_logger()
    status_logger = get_task_logger(config)
    await status_logger.start_step("Running Deep AI Diagnosis")

    logger.info("--- 🧠 [DIAGNOSIS] Starting Deep AI Diagnosis ---")

    if not llm:
        logger.warning("⚠️ [DIAGNOSIS] LLM not available. Falling back to basic structural issues.")
        await status_logger.complete_step("AI Diagnosis skipped (LLM unavailable)")
        # Fallback: Just pass the structural issues forward as the main issues
        structural = state.get("structural_issues", [])
        return {
            "objective_aware_issues": structural,
            "deep_diagnosis": {"error": "LLM unavailable", "diagnosed_issues": structural}
        }

    # Extract user answers if this is a follow-up iteration
    user_answers = state.get("user_clarification_answers", {})
    report_state = state.get("ai_generated_report") or {}
    pending_questions = state.get("clarification_questions") or report_state.get("clarification_questions", [])

    messages = state.get("messages", [])
    if pending_questions and messages:
        # If we had pending questions, the last message from the user is likely the answer
        last_msg = messages[-1]
        # Check if it's a HumanMessage (langchain object) or dict
        content = getattr(last_msg, "content", None) or (last_msg.get("content") if isinstance(last_msg, dict) else str(last_msg))
        
        user_answers = {
            "questions_asked": pending_questions,
            "user_provided_answer": content
        }
        logger.info(f"🧠 [DIAGNOSIS] Detected user answer to clarification questions: {content}")

    # 1. Build the context payload
    context_payload = {
        "platform": state.get("platform", "meta"),
        "campaign_configurations": state.get("campaign_configurations", []),
        "structural_issues": state.get("structural_issues", []),
        "account_budget_info": state.get("account_budget_info", {}),
        
        # Include previously collected signals
        "aggregated_signals": state.get("aggregated_signals", {}),
        
        # Include user answers if this is a follow-up iteration
        "user_clarification_answers": user_answers
    }

    if audit_logger:
        audit_logger.log_node_start(
            node_name="deep_diagnosis",
            file_name="deep_diagnosis.py",
            input_data={"context_keys": list(context_payload.keys())}
        )

    # 2. Invoke LLM
    logger.info("🧠 [DIAGNOSIS] Sending full context to LLM...")
    diagnosis_result = await _invoke_diagnosis_llm(context_payload)

    if diagnosis_result.get("status") == "error":
        logger.error(f"❌ [DIAGNOSIS] Failed: {diagnosis_result.get('error')}")
        await status_logger.complete_step("Deep Diagnosis encountered an error")
        return {"deep_diagnosis": diagnosis_result}

    # 3. Process the results
    issues = diagnosis_result.get("diagnosed_issues", [])
    questions = diagnosis_result.get("questions_for_user", [])
    assessment = diagnosis_result.get("overall_assessment", "")
    
    # We map the LLM's diagnosed issues back to the state key `objective_aware_issues` 
    # so the rest of the existing pipeline (compile_report) continues to work smoothly.
    
    if audit_logger:
        audit_logger.log_node_complete(
            node_name="deep_diagnosis",
            output_data={
                "issues_found": len(issues),
                "questions_asked": len(questions)
            },
            success=True
        )
        audit_logger.log_processing_step(f"Assessment: {assessment}")

    logger.info(f"🧠 [DIAGNOSIS] Complete. Found {len(issues)} root-cause issues and {len(questions)} questions.")
    await status_logger.complete_step(f"Diagnosis complete: {len(issues)} issues identified")

    return {
        "deep_diagnosis": diagnosis_result,
        "objective_aware_issues": issues, # Replace old rules_engine output
        "clarification_questions": questions
    }
