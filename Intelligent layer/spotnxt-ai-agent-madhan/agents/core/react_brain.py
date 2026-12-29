# agents/core/react_brain.py
"""
ReAct Brain: Multi-Iteration Think → Act → Observe Loop

Implements the full ReAct (Reasoning + Acting) pattern for agentic behavior.
Supports automatic follow-up action chaining based on observations.

The loop:
1. THINK: Analyze user message and context, select tool
2. ACT: Execute selected tool (or prepare for chat response)
3. OBSERVE: Analyze results, detect patterns, determine follow-ups
4. REPEAT: If follow-ups needed, go back to THINK with new context

Example flow:
    User: "Fix my campaign performance"
    
    🧠 THINK #1: "Need to diagnose first"
    ⚡ ACT #1: run_audit()
    👁️ OBSERVE #1: "Found CTR issue in creatives"
    
    🧠 THINK #2: "CTR issue detected, need creative analysis"
    ⚡ ACT #2: deep_creative_analysis()  ← Automatic!
    👁️ OBSERVE #2: "Images are blurry"
    
    🧠 THINK #3: "Now I can give recommendation"
    ⚡ ACT #3: generate_response()
"""

import logging
import traceback
import time
from typing import Dict, Any, Optional, List
from dataclasses import dataclass, field

from agents.state import AgentState
from agents.core.tool_selector import ToolSelectorBase, KeywordToolSelector, get_tool_selector

# Import observation rules
try:
    from agents.core.observation_rules import (
        ObservationAnalyzer, 
        FollowUpResolver,
        create_observation_analyzer,
        create_follow_up_resolver,
    )
    HAS_OBSERVATION_RULES = True
except ImportError:
    HAS_OBSERVATION_RULES = False

logger = logging.getLogger(__name__)


# =============================================================================
# CONFIGURATION
# =============================================================================

# Maximum iterations for the ReAct loop (prevents infinite loops)
MAX_REACT_ITERATIONS = 5

# Default tool selector type: "hybrid" = LLM primary with keyword fallback
DEFAULT_SELECTOR_TYPE = "hybrid"


# =============================================================================
# ITERATION HISTORY
# =============================================================================

@dataclass
class ReActIteration:
    """Records a single Think → Act → Observe iteration."""
    iteration: int
    think: Dict[str, Any]  # Tool selection result
    action: str            # Tool that was/will be executed
    observe: Dict[str, Any] = field(default_factory=dict)  # Observation results
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "iteration": self.iteration,
            "think": self.think,
            "action": self.action,
            "observe": self.observe,
        }


# =============================================================================
# REACT BRAIN CLASS
# =============================================================================

class ReActBrain:
    """
    ReAct-style brain with multi-iteration Think → Act → Observe pattern.
    
    Features:
    - Pluggable tool selector (keyword or LLM)
    - Multi-iteration support with automatic follow-ups
    - Observation-based decision making
    - Action chaining based on detected patterns
    - Loop protection with max iterations
    
    Usage:
        brain = ReActBrain()  # Uses KeywordToolSelector by default
        result = await brain.process(state)
        # result = {"intent": "EXECUTE", "tool": "audit", "react_history": [...]}
    """
    
    def __init__(
        self, 
        tool_selector: Optional[ToolSelectorBase] = None,
        observation_analyzer: Optional[Any] = None,
        follow_up_resolver: Optional[Any] = None,
    ):
        """
        Initialize ReAct brain with components.
        
        Args:
            tool_selector: Custom tool selector, or None for default KeywordToolSelector
            observation_analyzer: Analyzer for detecting observation patterns
            follow_up_resolver: Resolver for mapping observations to follow-up actions
        """
        self.selector = tool_selector or KeywordToolSelector()
        self.max_iterations = MAX_REACT_ITERATIONS
        
        # Initialize observation components
        if HAS_OBSERVATION_RULES:
            self.analyzer = observation_analyzer or create_observation_analyzer()
            self.resolver = follow_up_resolver or create_follow_up_resolver()
        else:
            self.analyzer = None
            self.resolver = None
        
        logger.info(f"🧠 ReActBrain initialized with:")
        logger.info(f"   - Selector: {type(self.selector).__name__}")
        logger.info(f"   - Observation Rules: {'Enabled' if HAS_OBSERVATION_RULES else 'Disabled'}")
        logger.info(f"   - Max Iterations: {self.max_iterations}")
    
    async def process(self, state: AgentState) -> Dict[str, Any]:
        """
        Main entry point for ReAct processing.
        
        Implements the full Think → Act → Observe loop with multi-iteration support.
        
        Args:
            state: Current agent state
            
        Returns:
            Dictionary with:
                - intent: "EXECUTE" or "ANSWER"
                - tool: Tool name or None
                - react_iteration: Current iteration number
                - react_history: List of all iterations
                - pending_follow_ups: Remaining follow-up actions
                - final_observations: Accumulated observations
        """
        messages = state.get("messages", [])
        if not messages:
            logger.debug("🧠 ReAct: No messages, returning ANSWER intent")
            return {"intent": "ANSWER", "tool": None}
        
        user_message = messages[-1].content
        logger.info(f"🧠 ReAct: Processing message: '{user_message[:50]}...'")
        logger.info(f"🧠 ReAct: FULL message: '{user_message}'")
        
        # Get existing iteration state or initialize
        current_iteration = state.get("react_iteration", 0)
        history = state.get("react_history", [])
        completed_actions = [h.get("action") for h in history if h.get("action")]
        pending_follow_ups = state.get("pending_follow_ups", [])
        
        # Build context for tool selection
        context = self._build_context(state)
        
        # Check if we're continuing from a previous iteration
        if current_iteration > 0 and pending_follow_ups:
            # OBSERVE phase from previous action
            last_action = completed_actions[-1] if completed_actions else None
            if last_action and self.analyzer:
                observation = self._observe_results(state, last_action, completed_actions)
                
                # Update pending follow-ups from observation
                if observation.get("follow_ups_needed"):
                    new_follow_ups = [f for f in observation["follow_ups_needed"] 
                                     if f not in pending_follow_ups]
                    pending_follow_ups.extend(new_follow_ups)
        
        # === ITERATION LOOP ===
        iteration = current_iteration + 1
        
        if iteration > self.max_iterations:
            logger.warning(f"🧠 ReAct: Max iterations ({self.max_iterations}) reached, forcing response")
            return self._create_response(
                intent="ANSWER",
                tool=None,
                iteration=iteration,
                history=history,
                pending_follow_ups=[],
                observations={"forced_stop": "Max iterations reached"}
            )
        
        logger.info(f"\n{'='*60}")
        logger.info(f"🧠 ReAct ITERATION #{iteration}")
        logger.info(f"{'='*60}")
        
        # === THINK Phase ===
        if pending_follow_ups:
            # We have pending follow-ups from observations
            next_action = self.resolver.get_next_action(pending_follow_ups) if self.resolver else None
            if next_action:
                selection = {
                    "tool": next_action["tool"],
                    "confidence": 0.9,
                    "reasoning": f"Follow-up from observation: {next_action['description']}",
                    "is_follow_up": True,
                }
                # Remove from pending
                pending_follow_ups = [f for f in pending_follow_ups if f != next_action["action"]]
                logger.info(f"   🧠 THINK #{iteration}: Following up with '{next_action['tool']}' - {next_action['description']}")
            else:
                # No valid follow-up found, proceed to response
                selection = await self._think(user_message, context)
        else:
            # Normal tool selection
            selection = await self._think(user_message, context)
        
        # === OBSERVE Phase (validate selection) ===
        validated_selection = self._validate_selection(selection, context)
        
        # Record this iteration
        iteration_record = ReActIteration(
            iteration=iteration,
            think=validated_selection,
            action=validated_selection.get("tool"),
        )
        history.append(iteration_record.to_dict())
        
        # === ACT Phase ===
        return self._act(
            selection=validated_selection,
            iteration=iteration,
            history=history,
            pending_follow_ups=pending_follow_ups,
        )
    
    def _build_context(self, state: AgentState) -> Dict[str, Any]:
        """Extract relevant context from state for tool selection."""
        return {
            "has_data": bool(state.get("meta_ads_data") or state.get("google_ads_data") or state.get("ads_data")),
            "has_report": bool(state.get("ai_generated_report")),
            "has_budget_proposal": bool(state.get("budget_proposal")),
            "has_creatives": bool(state.get("creatives")),
            "react_iteration": state.get("react_iteration", 0),
            "platform": state.get("platform", "meta"), # "meta" or "google"
            # Document upload context
            "has_document_to_process": bool(
                state.get("uploaded_document_text")
                and not state.get("document_understanding")
            ),
            "document_awaiting_verification": bool(state.get("document_awaiting_verification")),
            # Deep Audit Clarification Loop
            "has_pending_clarification": bool(state.get("clarification_questions") or (state.get("ai_generated_report") or {}).get("clarification_questions")),
            "clarification_questions": state.get("clarification_questions") or (state.get("ai_generated_report") or {}).get("clarification_questions", []),
        }
    
    async def _think(self, message: str, context: Dict[str, Any]) -> Dict[str, Any]:
        """
        THINK phase: Use tool selector to determine action.
        
        This is where the pluggable selector is used.
        For now, uses KeywordToolSelector.
        In future, can use LLMToolSelector.
        """
        logger.debug(f"   🧠 THINK: Analyzing user intent...")
        
        try:
            selection = await self.selector.select_tool(message, context)
            logger.info(f"   🧠 THINK: Selected '{selection.get('tool')}' "
                       f"(confidence={selection.get('confidence', 0):.2f})")
            logger.debug(f"      Reasoning: {selection.get('reasoning', 'N/A')}")
            return selection
            
        except Exception as e:
            logger.error(f"   🧠 THINK failed: {e}")
            return {
                "tool": None,
                "confidence": 0.0,
                "reasoning": f"Selection failed: {str(e)}"
            }
    
    def _observe_results(
        self, 
        state: AgentState, 
        last_action: str,
        completed_actions: List[str]
    ) -> Dict[str, Any]:
        """
        OBSERVE phase: Analyze action results for patterns.
        
        Uses ObservationAnalyzer to detect issues and trigger follow-ups.
        """
        if not self.analyzer:
            return {"patterns_found": [], "follow_ups_needed": [], "should_continue": False}
        
        logger.info(f"   👁️ OBSERVE: Analyzing results from '{last_action}'...")
        
        observation = self.analyzer.analyze(
            state=dict(state),
            last_action=last_action,
            completed_actions=completed_actions,
        )
        
        if observation.get("patterns_found"):
            for pattern in observation["patterns_found"]:
                logger.info(f"      👁️ Pattern detected: {pattern}")
        
        if observation.get("follow_ups_needed"):
            for follow_up in observation["follow_ups_needed"]:
                logger.info(f"      👁️ Follow-up needed: {follow_up}")
        
        return observation
    
    def _validate_selection(self, selection: Dict[str, Any], context: Dict[str, Any]) -> Dict[str, Any]:
        """
        Validate and potentially adjust selection based on context.
        
        Handles cases like:
        - Document upload waiting to be processed → always go to document_processor
        - User confirming/correcting after document analysis → stay in document_processor
        - User asks for budget help but no audit done → trigger audit first
        - Low confidence → default to chat
        """
        # HIGHEST PRIORITY: Document waiting to be processed
        if context.get("has_document_to_process"):
            return {
                "tool": "document_processor",
                "confidence": 1.0,
                "reasoning": "Uploaded document text present and not yet analyzed."
            }

        # HIGH PRIORITY: Document analysis done, waiting for user ack/approval
        if context.get("document_awaiting_verification"):
            return {
                "tool": "document_processor",
                "confidence": 1.0,
                "reasoning": "Document analysis pending user verification."
            }
            
        # HIGH PRIORITY: User is answering deep audit clarification questions
        if context.get("has_pending_clarification"):
            return {
                "tool": "audit",
                "confidence": 1.0,
                "reasoning": "User is answering clarification questions for the audit."
            }

        tool = selection.get("tool")
        confidence = selection.get("confidence", 0)
        
        # Handle confirmation words when there's a pending proposal
        if context.get("has_budget_proposal") and tool is None:
            return selection  # Let chat handle it
        
        # If confidence is too low, default to chat
        if tool and confidence < 0.15:
            logger.debug(f"   👁️ Low confidence ({confidence}), switching to chat")
            return {
                "tool": None,
                "confidence": 0.5,
                "reasoning": "Low confidence, defaulting to conversational response"
            }
        
        return selection
    
    def _act(
        self, 
        selection: Dict[str, Any],
        iteration: int,
        history: List[Dict],
        pending_follow_ups: List[str],
    ) -> Dict[str, Any]:
        """
        ACT phase: Return routing information for the graph.
        
        Converts tool selection into intent/tool format expected by the graph.
        Also tracks iteration state for multi-iteration support.
        """
        tool = selection.get("tool")
        reasoning = selection.get("reasoning", "")
        is_follow_up = selection.get("is_follow_up", False)
        
        action_type = "Follow-up" if is_follow_up else "Initial"
        logger.info(f"   ⚡ ACT: {action_type} action - {'Executing ' + tool if tool else 'Answering via chat'}")
        
        if tool:
            return self._create_response(
                intent="EXECUTE",
                tool=tool,
                iteration=iteration,
                history=history,
                pending_follow_ups=pending_follow_ups,
                observations={"reasoning": reasoning}
            )
        else:
            return self._create_response(
                intent="ANSWER",
                tool=None,
                iteration=iteration,
                history=history,
                pending_follow_ups=[],
                observations={"reasoning": reasoning}
            )
    
    def _create_response(
        self,
        intent: str,
        tool: Optional[str],
        iteration: int,
        history: List[Dict],
        pending_follow_ups: List[str],
        observations: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Create the response dictionary with all ReAct state."""
        return {
            "intent": intent,
            "tool": tool,
            "react_iteration": iteration,
            "react_history": history,
            "pending_follow_ups": pending_follow_ups,
            "final_observations": observations,
        }


# =============================================================================
# POST-ACTION OBSERVER NODE
# =============================================================================

async def react_observe_node(state: AgentState) -> Dict[str, Any]:
    """
    Observation node to run AFTER a tool completes.
    
    This node:
    1. Analyzes the results of the last action
    2. Detects patterns that need follow-up
    3. Updates pending_follow_ups in state
    4. Returns routing decision (continue loop or respond)
    
    To be used in the main graph after specialist nodes.
    """
    brain = get_react_brain()
    
    if not hasattr(brain, 'analyzer') or not brain.analyzer:
        # No observation rules, just continue to response
        return {"should_continue_react": False}
    
    history = state.get("react_history", [])
    completed_actions = [h.get("action") for h in history if h.get("action")]
    last_action = completed_actions[-1] if completed_actions else None
    
    if not last_action:
        return {"should_continue_react": False}
    
    logger.info(f"\n{'='*60}")
    logger.info(f"👁️ ReAct OBSERVE (Post-Action)")
    logger.info(f"{'='*60}")
    
    # Analyze results
    observation = brain.analyzer.analyze(
        state=dict(state),
        last_action=last_action,
        completed_actions=completed_actions,
    )
    
    # Check if we should continue the loop
    # IF the agent asked for clarification, we MUST STOP and ask the user, not run follow-ups!
    has_pending_clarification = bool(state.get("clarification_questions") or (state.get("ai_generated_report") or {}).get("clarification_questions"))
    
    if observation.get("should_continue") and observation.get("follow_ups_needed") and not has_pending_clarification:
        logger.info(f"   👁️ Follow-ups detected: {observation['follow_ups_needed']}")
        return {
            "should_continue_react": True,
            "pending_follow_ups": observation["follow_ups_needed"],
            "react_observations": observation["observations"],
            "addressed_patterns": observation.get("addressed_patterns", []),
        }
    
    if has_pending_clarification:
        logger.info(f"   👁️ Halting follow-ups because clarification is needed from the user.")
    
    logger.info(f"   👁️ No follow-ups needed, proceeding to response")
    return {
        "should_continue_react": False,
        "addressed_patterns": observation.get("addressed_patterns", []),
    }


# =============================================================================
# SUPERVISOR NODE FUNCTION
# =============================================================================

# Global ReAct brain instance
_react_brain: Optional[ReActBrain] = None


def get_react_brain() -> ReActBrain:
    """Get or create the global ReAct brain instance."""
    global _react_brain
    if _react_brain is None:
        _react_brain = ReActBrain(tool_selector=KeywordToolSelector())
    return _react_brain


async def react_supervisor_node(state: AgentState) -> Dict[str, Any]:
    """
    ReAct-powered supervisor node for the main graph.
    
    Drop-in replacement for the legacy supervisor_node.
    Uses the ReAct pattern for intelligent tool selection with multi-iteration support.
    
    Args:
        state: Current agent state
        
    Returns:
        Dictionary with intent, tool, and ReAct iteration state
    """
    brain = get_react_brain()
    return await brain.process(state)


# =============================================================================
# UTILITY: SET CUSTOM SELECTOR
# =============================================================================

def set_tool_selector(selector: ToolSelectorBase) -> None:
    """
    Replace the tool selector in the global ReAct brain.
    
    Use this to swap in your custom LLM-based selector:
    
        from agents.core.react_brain import set_tool_selector
        from my_module import MyLLMToolSelector
        
        set_tool_selector(MyLLMToolSelector(my_llm_client))
    """
    global _react_brain
    if _react_brain is None:
        _react_brain = ReActBrain(tool_selector=selector)
    else:
        _react_brain.selector = selector
    logger.info(f"🔄 Tool selector updated to: {type(selector).__name__}")


def reset_react_brain() -> None:
    """Reset the global ReAct brain instance. Useful for testing."""
    global _react_brain
    _react_brain = None
    logger.info("🔄 ReAct brain reset")
