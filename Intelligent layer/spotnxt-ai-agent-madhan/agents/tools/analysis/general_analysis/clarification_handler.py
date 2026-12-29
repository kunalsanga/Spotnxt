# agents/tools/analysis/general_analysis/clarification_handler.py
"""
AUDIT REWORK v2 — Clarification Handler Node

Checks if the Deep Diagnosis LLM generated questions for the user.
If so, it signals to the graph (and eventually the UI) that the agent
needs clarification before finalizing the report.
"""

import logging
from typing import Dict, Any
from langchain_core.runnables import RunnableConfig
from agents.state import AgentState
from agents.utils import get_task_logger

try:
    from utils.audit_logger import get_audit_logger
except ImportError:
    def get_audit_logger(): return None

logger = logging.getLogger(__name__)


async def clarification_check_node(
    state: AgentState,
    config: RunnableConfig
) -> Dict[str, Any]:
    """
    Checks if there are clarification questions from the deep diagnosis.
    If the user has already answered them (via state.user_clarification_answers),
    or if there are no questions, it proceeds.
    """
    audit_logger = get_audit_logger()
    status_logger = get_task_logger(config)
    await status_logger.start_step("Checking for clarification needs")

    logger.info("--- ❓ [CLARIFICATION] Checking if user input is needed ---")

    questions = state.get("clarification_questions", [])
    user_answers = state.get("user_clarification_answers", {})

    # If we have questions, and the user hasn't provided answers for them yet
    needs_clarification = len(questions) > 0 and not user_answers

    if audit_logger:
        audit_logger.log_node_start(
            node_name="clarification_check",
            file_name="clarification_handler.py",
            input_data={
                "questions_count": len(questions),
                "has_answers": bool(user_answers)
            }
        )
        audit_logger.log_node_complete(
            node_name="clarification_check",
            output_data={"needs_clarification": needs_clarification},
            success=True
        )

    if needs_clarification:
        logger.info(f"❓ [CLARIFICATION] Agent needs user input for {len(questions)} questions.")
        await status_logger.complete_step("Agent paused to ask clarification questions")
        
        # We set clarification_needed = True. 
        # The main Supervisor/Agent loop should check this state variable
        # and prompt the user instead of finalizing the tool call normally.
        return {
            "clarification_needed": True,
            "intent": "ASK_CLARIFICATION" # Signal to supervisor
        }
    else:
        logger.info("✅ [CLARIFICATION] No clarification needed. Proceeding to final report.")
        await status_logger.complete_step("No clarification needed, proceeding")
        
        return {
            "clarification_needed": False
        }
