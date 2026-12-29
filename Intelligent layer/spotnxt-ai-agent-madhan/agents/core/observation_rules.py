# agents/core/observation_rules.py
"""
Observation Rules for Multi-Iteration ReAct Pattern

Defines the rules for automatic follow-up actions based on observation patterns.
When an action completes, analyze its results and determine if follow-up is needed.

Example flow:
    1. Audit runs → detects CTR issue (0.07%)
    2. ObservationAnalyzer finds "ctr_issue" pattern
    3. FollowUpResolver maps to "deep_creative_analysis"
    4. ReAct loop triggers deep_creative_analysis automatically
"""

import logging
from typing import Dict, Any, List, Optional, Tuple
from dataclasses import dataclass, field
from enum import Enum

logger = logging.getLogger(__name__)


# =============================================================================
# SEVERITY LEVELS
# =============================================================================

class Severity(Enum):
    """Issue severity levels for triggering follow-ups."""
    LOW = 1
    MEDIUM = 2
    HIGH = 3
    CRITICAL = 4


# =============================================================================
# OBSERVATION PATTERNS
# =============================================================================

@dataclass
class ObservationPattern:
    """Defines a pattern to detect in action results."""
    name: str
    description: str
    severity: Severity
    follow_up_action: Optional[str] = None
    
    # Conditions for triggering (any match triggers)
    metric_conditions: Dict[str, Any] = field(default_factory=dict)
    keyword_triggers: List[str] = field(default_factory=list)


# Pattern definitions for different issues
OBSERVATION_PATTERNS: Dict[str, ObservationPattern] = {
    # CTR Issues → Creative Analysis
    "ctr_issue": ObservationPattern(
        name="ctr_issue",
        description="Click-through rate is below acceptable threshold",
        severity=Severity.HIGH,
        follow_up_action="deep_creative_analysis",
        metric_conditions={
            "ctr": {"operator": "<", "value": 0.5},  # CTR < 0.5%
        },
        keyword_triggers=["low ctr", "poor click", "no clicks", "not clicking"]
    ),
    
    # Creative Quality Issues
    "creative_quality_low": ObservationPattern(
        name="creative_quality_low",
        description="Creative quality scores are below threshold",
        severity=Severity.HIGH,
        follow_up_action="deep_creative_analysis",
        metric_conditions={
            "creative_quality_score": {"operator": "<", "value": 60},
        },
        keyword_triggers=["blurry", "low quality", "poor visual", "bad image"]
    ),
    
    # High CPM Issues → Audience Review
    "high_cpm": ObservationPattern(
        name="high_cpm",
        description="Cost per thousand impressions is too high",
        severity=Severity.MEDIUM,
        follow_up_action="audience_analysis",
        metric_conditions={
            "cpm": {"operator": ">", "value": 20},  # CPM > $20
        },
        keyword_triggers=["expensive", "high cost", "costly impressions"]
    ),
    
    # Budget Inefficiency → Budget Optimization
    "budget_inefficiency": ObservationPattern(
        name="budget_inefficiency",
        description="Budget is not being used efficiently",
        severity=Severity.MEDIUM,
        follow_up_action="budget_optimization",
        metric_conditions={
            "roas": {"operator": "<", "value": 1.0},  # ROAS < 1x
            "efficiency_score": {"operator": "<", "value": 50},
        },
        keyword_triggers=["wasting budget", "inefficient spend", "low return"]
    ),
    
    # Conversion Funnel Issues
    "conversion_drop": ObservationPattern(
        name="conversion_drop",
        description="Conversion rate has dropped significantly",
        severity=Severity.CRITICAL,
        follow_up_action="funnel_analysis",
        metric_conditions={
            "conversion_rate": {"operator": "<", "value": 1.0},  # < 1%
        },
        keyword_triggers=["not converting", "no purchases", "drop in sales"]
    ),
    
    # Ad Fatigue Detection
    "ad_fatigue": ObservationPattern(
        name="ad_fatigue",
        description="Ads are showing signs of creative fatigue",
        severity=Severity.MEDIUM,
        follow_up_action="deep_creative_analysis",
        metric_conditions={
            "frequency": {"operator": ">", "value": 3.0},  # Frequency > 3
        },
        keyword_triggers=["fatigue", "seen too many times", "overexposed"]
    ),
}


# =============================================================================
# OBSERVATION ANALYZER
# =============================================================================

class ObservationAnalyzer:
    """
    Analyzes action results to find patterns that trigger follow-ups.
    
    This is the "Observe" phase of the ReAct loop.
    """
    
    def __init__(self, patterns: Dict[str, ObservationPattern] = None):
        self.patterns = patterns or OBSERVATION_PATTERNS
    
    def analyze(
        self, 
        state: Dict[str, Any], 
        last_action: str,
        completed_actions: List[str] = None
    ) -> Dict[str, Any]:
        """
        Analyze state after an action to find observation patterns.
        
        Args:
            state: Current agent state with action results
            last_action: The action that just completed
            completed_actions: List of actions already completed (to avoid loops)
            
        Returns:
            Dict with:
                - patterns_found: List of matched pattern names
                - follow_ups_needed: List of follow-up actions to trigger
                - observations: Human-readable observations
                - should_continue: Whether more iterations are needed
        """
        completed = completed_actions or []
        patterns_found = []
        follow_ups_needed = []
        observations = []
        
        # Track which patterns have already been addressed (by their follow-up action)
        # This prevents infinite loops where the same issue keeps triggering the same follow-up
        addressed_patterns = state.get("addressed_patterns", [])
        
        logger.info(f"👁️ OBSERVE: Analyzing results from '{last_action}'...")
        
        # If we just ran a follow-up action (creative, budget), mark related patterns as addressed
        if last_action in ("creative", "audit", "budget"):
            # Map tools back to patterns they address
            TOOL_TO_PATTERN_MAP = {
                "creative": ["ctr_issue", "creative_quality_low", "ad_fatigue"],
                "budget": ["budget_inefficiency", "high_cpm"],
                "audit": [],  # Audit doesn't address patterns, it discovers them
            }
            newly_addressed = TOOL_TO_PATTERN_MAP.get(last_action, [])
            addressed_patterns = list(set(addressed_patterns + newly_addressed))
        
        # Extract relevant data from state based on last action
        analysis_data = self._extract_analysis_data(state, last_action)
        
        # Check each pattern
        for pattern_name, pattern in self.patterns.items():
            # Skip patterns that have already been addressed
            if pattern_name in addressed_patterns:
                logger.debug(f"   👁️ Pattern '{pattern_name}' already addressed, skipping")
                continue
                
            if self._check_pattern(analysis_data, pattern):
                patterns_found.append(pattern_name)
                observations.append(f"Detected: {pattern.description}")
                
                # Add follow-up if not already completed
                if pattern.follow_up_action and pattern.follow_up_action not in completed:
                    follow_ups_needed.append(pattern.follow_up_action)
                    logger.info(f"   👁️ Pattern '{pattern_name}' → Follow-up: {pattern.follow_up_action}")
        
        # Determine if we should continue
        should_continue = len(follow_ups_needed) > 0
        
        result = {
            "patterns_found": patterns_found,
            "follow_ups_needed": follow_ups_needed,
            "observations": observations,
            "should_continue": should_continue,
            "last_action": last_action,
            "addressed_patterns": addressed_patterns,  # Pass back for state update
        }
        
        if should_continue:
            logger.info(f"   👁️ OBSERVE: Found {len(follow_ups_needed)} follow-up(s) needed")
        else:
            logger.info(f"   👁️ OBSERVE: No follow-ups needed, ready to respond")
        
        return result
    
    def _extract_analysis_data(self, state: Dict[str, Any], last_action: str) -> Dict[str, Any]:
        """Extract relevant metrics and keywords from state based on last action."""
        data = {}
        
        # Extract from audit report
        report = state.get("ai_generated_report", {})
        if report:
            summary = report.get("summary", {})
            data["health_score"] = summary.get("health_score", 100)
            
            # Extract issues
            issues = report.get("issues", [])
            data["issues"] = issues
            data["issue_keywords"] = " ".join([
                str(i.get("issue", "")) + " " + str(i.get("description", ""))
                for i in issues
            ]).lower()
            
            # Extract metrics from spotlight
            spotlight = report.get("spotlight_card", {})
            data["main_issue"] = spotlight.get("issue_title", "").lower()
        
        # Extract from campaign metrics
        campaigns = state.get("campaign_overview_table", [])
        if campaigns:
            # Calculate average CTR across campaigns
            ctrs = [c.get("ctr", 0) for c in campaigns if c.get("ctr")]
            data["ctr"] = sum(ctrs) / len(ctrs) if ctrs else 0
            
            # Calculate average CPM
            cpms = [c.get("cpm", 0) for c in campaigns if c.get("cpm")]
            data["cpm"] = sum(cpms) / len(cpms) if cpms else 0
            
            # Calculate average ROAS
            roas_list = [c.get("roas", 0) for c in campaigns if c.get("roas")]
            data["roas"] = sum(roas_list) / len(roas_list) if roas_list else 0
            
            # Calculate average frequency
            freqs = [c.get("frequency", 0) for c in campaigns if c.get("frequency")]
            data["frequency"] = sum(freqs) / len(freqs) if freqs else 0
        
        # Extract from creative analysis
        creatives = state.get("creatives", [])
        if creatives:
            quality_scores = [c.get("quality_score", 100) for c in creatives if c.get("quality_score")]
            data["creative_quality_score"] = sum(quality_scores) / len(quality_scores) if quality_scores else 100
        
        # Extract from objective analysis
        objective_issues = state.get("objective_aware_issues", [])
        if objective_issues:
            data["objective_issues"] = objective_issues
            data["objective_keywords"] = " ".join([
                str(i.get("issue", "")) for i in objective_issues
            ]).lower()
        
        return data
    
    def _check_pattern(self, data: Dict[str, Any], pattern: ObservationPattern) -> bool:
        """Check if a pattern matches the observation data."""
        # Check metric conditions
        for metric, condition in pattern.metric_conditions.items():
            value = data.get(metric)
            if value is not None:
                operator = condition.get("operator")
                threshold = condition.get("value")
                
                if operator == "<" and value < threshold:
                    logger.debug(f"      Pattern '{pattern.name}': {metric}={value} < {threshold} ✓")
                    return True
                elif operator == ">" and value > threshold:
                    logger.debug(f"      Pattern '{pattern.name}': {metric}={value} > {threshold} ✓")
                    return True
                elif operator == "==" and value == threshold:
                    return True
        
        # Check keyword triggers in issue descriptions
        combined_text = (
            data.get("issue_keywords", "") + " " +
            data.get("main_issue", "") + " " +
            data.get("objective_keywords", "")
        ).lower()
        
        for keyword in pattern.keyword_triggers:
            if keyword in combined_text:
                logger.debug(f"      Pattern '{pattern.name}': keyword '{keyword}' found ✓")
                return True
        
        return False


# =============================================================================
# FOLLOW-UP RESOLVER
# =============================================================================

class FollowUpResolver:
    """
    Resolves follow-up actions and maps them to executable tools.
    
    This bridges observation patterns to actual tool execution.
    """
    
    # Map follow-up action names to tool names and configurations
    ACTION_MAPPINGS = {
        "deep_creative_analysis": {
            "tool": "creative",
            "description": "Deep dive into creative quality and recommendations",
            "priority": 1,
        },
        "budget_optimization": {
            "tool": "budget",
            "description": "Optimize budget allocation based on performance",
            "priority": 2,
        },
        "audience_analysis": {
            "tool": "audience",  # Future tool
            "description": "Analyze and optimize audience targeting",
            "priority": 3,
        },
        "funnel_analysis": {
            "tool": "funnel",  # Future tool
            "description": "Analyze conversion funnel drop-offs",
            "priority": 1,
        },
    }
    
    def resolve(self, follow_ups: List[str]) -> List[Dict[str, Any]]:
        """
        Resolve follow-up action names to tool configurations.
        
        Returns sorted list by priority (highest priority first).
        """
        resolved = []
        
        for action in follow_ups:
            if action in self.ACTION_MAPPINGS:
                mapping = self.ACTION_MAPPINGS[action]
                resolved.append({
                    "action": action,
                    "tool": mapping["tool"],
                    "description": mapping["description"],
                    "priority": mapping["priority"],
                })
        
        # Sort by priority (lower number = higher priority)
        resolved.sort(key=lambda x: x["priority"])
        
        return resolved
    
    def get_next_action(self, follow_ups: List[str]) -> Optional[Dict[str, Any]]:
        """Get the highest priority follow-up action."""
        resolved = self.resolve(follow_ups)
        return resolved[0] if resolved else None


# =============================================================================
# UTILITY FUNCTIONS
# =============================================================================

def create_observation_analyzer() -> ObservationAnalyzer:
    """Factory function to create configured ObservationAnalyzer."""
    return ObservationAnalyzer(OBSERVATION_PATTERNS)


def create_follow_up_resolver() -> FollowUpResolver:
    """Factory function to create configured FollowUpResolver."""
    return FollowUpResolver()
