# agents/core/tool_selector.py
"""
Pluggable Tool Selector Interface

This module provides an abstract interface for tool selection that can be 
implemented with different strategies:
- KeywordToolSelector: Enhanced keyword matching (default, zero LLM cost)
- Future: LLMToolSelector with your custom LLM

Usage:
    selector = KeywordToolSelector()  # or your custom implementation
    result = await selector.select_tool("why aren't my ads working?", context)
    # result = {"tool": "audit", "confidence": 0.8, "reasoning": "..."}
"""

import logging
import re
from abc import ABC, abstractmethod
from typing import Dict, Any, Optional, List

logger = logging.getLogger(__name__)


# =============================================================================
# ABSTRACT BASE CLASS
# =============================================================================

class ToolSelectorBase(ABC):
    """
    Abstract base class for tool selection.
    
    Implement this interface to create your own tool selector:
    - KeywordToolSelector (default): Uses enhanced keyword matching
    - LLMToolSelector (future): Uses your custom LLM for intelligent selection
    """
    
    @abstractmethod
    async def select_tool(
        self, 
        message: str, 
        context: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Select the appropriate tool based on user message and context.
        
        Args:
            message: The user's message
            context: Current agent state context, containing:
                - has_data: bool - Whether campaign data is loaded
                - has_report: bool - Whether audit report exists
                - has_budget_proposal: bool - Whether budget proposal exists
        
        Returns:
            Dictionary with:
                - tool: str | None - Selected tool name or None for chat
                - confidence: float - Confidence score 0.0 to 1.0
                - reasoning: str - Explanation of why this tool was selected
        """
        pass


# =============================================================================
# TOOL DEFINITIONS
# =============================================================================

AVAILABLE_TOOLS = {
    "audit": {
        "description": "Comprehensive campaign performance audit",
        "keywords": ["audit", "analyze", "review", "check", "issue", "problem", 
                     "performance", "health", "diagnose", "wrong", "help", "fix",
                     "google", "meta", "facebook"],
        "patterns": [
            r"why.*(not|aren't|isn't).*(work|click|convert)",
            r"what'?s?\s*(wrong|the issue|the problem)",
            r"(check|look at|analyze).*(campaign|ads?|account)",
            r"(my|our)\s+ads?\s+(aren't|not|isn't)",
            r"(low|bad|poor|dropping)\s+(performance|ctr|roas|results)",
            r"fix\s+(my|our|the)?\s*(campaign|ads?|performance)",  # NEW: "fix my campaign"
            r"(audit|analyze|review)\s+(my|our|the)?\s*(google|meta|facebook)\s*(ads|account|campaign)",
        ],
        "requires_data": False,
    },
    "budget": {
        "description": "Budget optimization and reallocation",
        "keywords": ["budget", "spend", "allocate", "optimize", "scale", 
                     "increase", "decrease", "money", "cost"],
        "patterns": [
            r"(optimize|fix|adjust|change).*(budget|spend)",
            r"(scale|grow|increase).*(campaign|ads?|spend)",
            r"(reduce|cut|lower).*(cost|spend|budget)",
            r"how much.*(spend|budget|allocate)",
        ],
        "requires_data": True,  # Needs audit report first
    },
    "creative": {
        "description": "Deep dive into ad creatives",
        "keywords": ["creative", "image", "video", "visual", "design", "ad copy"],
        "patterns": [
            r"(check|review|analyze).*(creative|image|video)",
            r"(my|our)\s+(image|video|creative)",
        ],
        "requires_data": False,
    },
    "competitor": {
        "description": "Analyze competitor ads and provide optimization recommendations",
        "keywords": ["competitor", "competition", "competitors", "competitive", "compare", "benchmark", "rivals", "others"],
        "patterns": [
            r"competitor",  # Simple match for any mention of competitor
            r"competition",  # Simple match for competition
            r"what.*(competitor|others|competition|rival).*(doing|running)",
            r"compare.*(ads?|campaign|creative)",
            r"(beat|outperform).*(competitor|competition)",
            r"(competitor|competitive).*(analysis|intelligence|insight)",
            r"how.*others",  # "how are others doing"
        ],
        "requires_data": False,  # Can work without prior audit
    },
    # NOTE: document_processor is NOT keyword-triggered.
    # It is triggered purely by state (uploaded_document_text present).
    # The react_brain._validate_selection handles routing to it.
    "document_processor": {
        "description": "Parse and intelligently interpret an uploaded document (PDF/CSV/DOCX/XLSX/TXT/JSON)",
        "keywords": [],
        "patterns": [],
        "requires_data": False,
    },
}


# =============================================================================
# KEYWORD TOOL SELECTOR (DEFAULT)
# =============================================================================

class KeywordToolSelector(ToolSelectorBase):
    """
    Enhanced keyword-based tool selector.
    
    Uses a combination of:
    1. Direct keyword matching
    2. Regex pattern matching for natural language
    3. Context-aware selection (e.g., requires report for budget)
    
    This is the default selector with zero LLM cost.
    """
    
    def __init__(self, tools: Dict[str, Dict] = None):
        self.tools = tools or AVAILABLE_TOOLS
    
    async def select_tool(
        self, 
        message: str, 
        context: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Select tool using enhanced keyword and pattern matching.
        """
        message_lower = message.lower().strip()
        has_data = context.get("has_data", False)
        has_report = context.get("has_report", False)
        
        logger.info(f"🔍 KeywordToolSelector analyzing FULL message: '{message_lower}'")
        logger.info(f"🔍 Context: has_data={has_data}, has_report={has_report}")
        
        best_match = None
        best_score = 0.0
        all_scores = {}
        
        for tool_name, tool_info in self.tools.items():
            score, debug_info = self._calculate_match_score_debug(message_lower, tool_info)
            all_scores[tool_name] = {"score": score, **debug_info}
            
            logger.info(f"   📊 {tool_name}: score={score:.2f} | keywords={debug_info['keyword_matches']} | pattern={debug_info['pattern_matched']}")
            
            # Check if tool requirements are met
            if tool_info.get("requires_data") and not has_report:
                # For budget, we need an audit first
                if tool_name == "budget" and score > 0:
                    logger.info(f"   ⚠️ {tool_name} matched but requires report first")
                    # If they're asking about budget without a report, trigger audit
                    return {
                        "tool": "audit",
                        "confidence": 0.7,
                        "reasoning": f"User asked about {tool_name}, but need audit data first"
                    }
                continue
            
            if score > best_score:
                best_score = score
                best_match = tool_name
        
        logger.info(f"   🏆 WINNER: {best_match} (score={best_score:.2f}) | All scores: { {k: v['score'] for k, v in all_scores.items()} }")
        
        if best_match and best_score >= 0.15:
            logger.info(f"   ✅ Selected tool: {best_match} (confidence: {best_score:.2f})")
            return {
                "tool": best_match,
                "confidence": best_score,
                "reasoning": f"Matched keywords/patterns for {best_match}"
            }
        
        logger.info(f"   💬 No tool matched (best_score={best_score:.2f}), will use chat response")
        return {
            "tool": None,
            "confidence": 1.0,
            "reasoning": "No specific tool needed, conversational response"
        }
    
    def _calculate_match_score_debug(self, message: str, tool_info: Dict) -> tuple:
        """Calculate match score with debug info."""
        score = 0.0
        debug_info = {"keyword_matches": [], "pattern_matched": None}
        
        # Check keywords (each keyword adds 0.3, max 0.9)
        keywords = tool_info.get("keywords", [])
        matched_keywords = [kw for kw in keywords if kw in message]
        debug_info["keyword_matches"] = matched_keywords
        score += min(len(matched_keywords) * 0.3, 0.9)
        
        # Check regex patterns (each pattern adds 0.3, max 0.6)
        patterns = tool_info.get("patterns", [])
        for pattern in patterns:
            try:
                if re.search(pattern, message, re.IGNORECASE):
                    score += 0.3
                    debug_info["pattern_matched"] = pattern
                    break  # One pattern match is enough
            except re.error:
                continue
        
        return min(score, 1.0), debug_info
    
    def _calculate_match_score(self, message: str, tool_info: Dict) -> float:
        """Calculate match score based on keywords and patterns."""
        score, _ = self._calculate_match_score_debug(message, tool_info)
        return score


# =============================================================================
# LLM TOOL SELECTOR 
# =============================================================================

class LLMToolSelector(ToolSelectorBase):
    """
    LLM-powered tool selector using Azure OpenAI.
    
    Uses a fast model (gpt-4.1-nano) to understand user intent and select
    the appropriate tool with high accuracy.
    """
    
    def __init__(self, tools: Dict[str, Dict] = None):
        self.tools = tools or AVAILABLE_TOOLS
        self._llm = None
    
    def _get_llm(self):
        """Lazy initialization of LLM client."""
        if self._llm is None:
            import os
            from langchain_openai import AzureChatOpenAI
            
            self._llm = AzureChatOpenAI(
                azure_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT_FAST") or os.getenv("AZURE_OPENAI_ENDPOINT"),
                api_key=os.getenv("AZURE_OPENAI_KEY_FAST") or os.getenv("AZURE_OPENAI_KEY"),
                api_version=os.getenv("AZURE_API_VERSION", "2025-01-01-preview"),
                deployment_name=os.getenv("AZURE_FAST_MODEL_DEPLOYMENT", "gpt-5-nano"),
                temperature=0,  # Deterministic for classification
                max_tokens=100,  # Short response needed
            )
        return self._llm
    
    def _build_prompt(self, message: str, context: Dict[str, Any]) -> str:
        """Build the tool selection prompt."""
        tools_description = "\n".join([
            f"- **{name}**: {info['description']}"
            for name, info in self.tools.items()
        ])
        
        context_info = []
        if context.get("has_report"):
            context_info.append("User has an existing audit report")
        if context.get("has_data"):
            context_info.append("Campaign data is loaded")
        if context.get("has_budget_proposal"):
            context_info.append("Budget proposal exists")
        
        context_str = ", ".join(context_info) if context_info else "No prior context"
        
        return f"""You are a tool selector for an AI marketing assistant. Based on the user's message, select the most appropriate tool.

Available tools:
{tools_description}
- **chat**: General conversation, questions, or when no specific tool is needed

Context: {context_str}

User message: "{message}"

Respond with ONLY a JSON object in this exact format:
{{"tool": "tool_name", "confidence": 0.0-1.0, "reasoning": "brief explanation"}}

If the user is just chatting or asking a general question, use "chat" as the tool.
"""
    
    def _parse_response(self, response_text: str) -> Dict[str, Any]:
        """Parse the LLM response into structured output."""
        import json
        
        try:
            # Try to extract JSON from response
            text = response_text.strip()
            
            # Handle markdown code blocks
            if "```json" in text:
                text = text.split("```json")[1].split("```")[0].strip()
            elif "```" in text:
                text = text.split("```")[1].split("```")[0].strip()
            
            result = json.loads(text)
            
            # Normalize tool name
            tool = result.get("tool", "").lower().strip()
            if tool == "chat" or tool == "none" or tool == "":
                tool = None
            elif tool not in self.tools:
                # Unknown tool, default to None
                logger.warning(f"   ⚠️ LLM selected unknown tool: {tool}")
                tool = None
            
            return {
                "tool": tool,
                "confidence": float(result.get("confidence", 0.8)),
                "reasoning": result.get("reasoning", "LLM selection")
            }
            
        except (json.JSONDecodeError, KeyError, ValueError) as e:
            logger.warning(f"   ⚠️ Failed to parse LLM response: {e}")
            return {
                "tool": None,
                "confidence": 0.5,
                "reasoning": f"Parse error: {str(e)}"
            }
    
    async def select_tool(
        self, 
        message: str, 
        context: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Select tool using LLM to understand user intent.
        """
        logger.debug(f"🤖 LLMToolSelector analyzing: '{message[:50]}...'")
        
        try:
            llm = self._get_llm()
            prompt = self._build_prompt(message, context)
            
            # Make LLM call
            response = await llm.ainvoke(prompt)
            result = self._parse_response(response.content)
            
            # Check context requirements
            if result["tool"] == "budget" and not context.get("has_report"):
                logger.debug(f"   ⚠️ budget selected but requires report first")
                return {
                    "tool": "audit",
                    "confidence": 0.8,
                    "reasoning": "User asked about budget, but need audit data first"
                }
            
            logger.info(f"   ✅ LLM selected tool: {result['tool']} (confidence: {result['confidence']:.2f})")
            return result
            
        except Exception as e:
            logger.error(f"   ❌ LLM selection failed: {e}")
            raise  # Let caller handle fallback


# =============================================================================
# HYBRID TOOL SELECTOR (LLM PRIMARY, KEYWORD FALLBACK)
# =============================================================================

class HybridToolSelector(ToolSelectorBase):
    """
    Hybrid tool selector: LLM as primary, keyword as fallback.
    
    Flow:
    1. Try LLM selection first (best accuracy)
    2. If LLM fails (error/timeout), fall back to keyword selection
    
    This ensures reliability while leveraging LLM intelligence.
    """
    
    def __init__(self, tools: Dict[str, Dict] = None):
        self.tools = tools or AVAILABLE_TOOLS
        self.llm_selector = LLMToolSelector(self.tools)
        self.keyword_selector = KeywordToolSelector(self.tools)
    
    async def select_tool(
        self, 
        message: str, 
        context: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Select tool using LLM with keyword fallback.
        """
        try:
            # Primary: LLM selection
            result = await self.llm_selector.select_tool(message, context)
            result["selector"] = "llm"
            return result
            
        except Exception as e:
            # Fallback: Keyword selection
            logger.warning(f"🔄 LLM failed, falling back to keyword selector: {e}")
            result = await self.keyword_selector.select_tool(message, context)
            result["selector"] = "keyword_fallback"
            return result


# =============================================================================
# FACTORY FUNCTION
# =============================================================================

def get_tool_selector(selector_type: str = "hybrid") -> ToolSelectorBase:
    """
    Factory function to get the appropriate tool selector.
    
    Args:
        selector_type: 
            - "hybrid" (default): LLM primary with keyword fallback
            - "llm": LLM only (will error if LLM fails)
            - "keyword": Keyword only (zero cost, less accurate)
    
    Returns:
        ToolSelectorBase instance
    """
    if selector_type == "hybrid":
        return HybridToolSelector()
    elif selector_type == "llm":
        return LLMToolSelector()
    elif selector_type == "keyword":
        return KeywordToolSelector()
    else:
        raise ValueError(f"Unknown selector type: {selector_type}")

