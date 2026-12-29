# agents/tools/analysis/creative_analysis/deep_creative_analysis.py
"""
Deep Creative Analysis Tool

A specialized follow-up tool triggered when CTR or creative quality issues are detected.
This provides detailed analysis beyond the standard creative audit.

Features:
- Detailed image quality assessment (blur, contrast, text legibility)
- Ad copy effectiveness evaluation
- Hook strength analysis
- Specific improvement suggestions per creative
- Priority ranking of issues

Example flow:
    Audit → detects "ctr_issue" → triggers this tool automatically
    Deep Analysis → finds "blurry images, weak hook" → recommendations
"""

import logging
from typing import Dict, Any, List, Optional
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


# =============================================================================
# ANALYSIS CRITERIA
# =============================================================================

@dataclass
class CreativeIssue:
    """Represents an issue found in a creative."""
    creative_id: str
    issue_type: str
    severity: str  # "low", "medium", "high", "critical"
    description: str
    recommendation: str
    confidence: float = 0.0


@dataclass 
class DeepCreativeReport:
    """Comprehensive creative analysis report."""
    creative_id: str
    creative_name: str
    issues: List[CreativeIssue] = field(default_factory=list)
    quality_score: int = 100
    improvement_priority: int = 0  # Lower = more urgent
    summary: str = ""
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "creative_id": self.creative_id,
            "creative_name": self.creative_name,
            "issues": [{"type": i.issue_type, "severity": i.severity, 
                       "description": i.description, "recommendation": i.recommendation}
                      for i in self.issues],
            "quality_score": self.quality_score,
            "improvement_priority": self.improvement_priority,
            "summary": self.summary,
        }


# =============================================================================
# ISSUE DETECTION RULES
# =============================================================================

CREATIVE_ISSUE_RULES = {
    "blurry_image": {
        "check_field": "image_quality",
        "threshold": 60,
        "operator": "<",
        "severity": "high",
        "description": "Your ad image looks blurry or low quality. This makes your brand look unprofessional.",
        "recommendation": "Use a sharp, high-resolution image (at least 1080x1080 pixels). Take a new photo if needed."
    },
    "weak_hook": {
        "check_field": "hook_score",
        "threshold": 50,
        "operator": "<",
        "severity": "high",
        "description": "The opening of your ad doesn't grab attention. People decide in 1-3 seconds whether to stop scrolling.",
        "recommendation": "Start with something surprising — a bold question, a striking visual, or a relatable problem statement."
    },
    "low_contrast": {
        "check_field": "contrast_score",
        "threshold": 40,
        "operator": "<",
        "severity": "medium",
        "description": "The text on your ad is hard to read because the colors blend together.",
        "recommendation": "Use darker text on light backgrounds (or vice versa). Add a slight shadow behind text for readability."
    },
    "too_much_text": {
        "check_field": "text_ratio",
        "threshold": 0.2,
        "operator": ">",
        "severity": "medium",
        "description": "Your ad image has too much text on it. Meta shows these ads to fewer people.",
        "recommendation": "Keep text minimal on the image — put detailed info in the caption instead."
    },
    "missing_cta": {
        "check_field": "has_cta",
        "threshold": True,
        "operator": "==",
        "check_false": True,
        "severity": "high",
        "description": "Your ad doesn't tell people what to do next. Without a clear next step, people just scroll past.",
        "recommendation": "Add a clear action button like 'Shop Now', 'Learn More', or 'Sign Up'."
    },
    "poor_video_quality": {
        "check_field": "video_quality_score",
        "threshold": 60,
        "operator": "<",
        "severity": "high",
        "description": "Your video quality is low — it may look grainy, shaky, or poorly lit on mobile.",
        "recommendation": "Record in good lighting, keep the camera steady, and export at 1080p resolution or higher."
    },
    "ad_fatigue_risk": {
        "check_field": "frequency",
        "threshold": 3.5,
        "operator": ">",
        "severity": "medium",
        "description": "The same people keep seeing this ad. They're likely starting to ignore it.",
        "recommendation": "Create 2-3 fresh versions of this ad, or expand your audience to reach new people."
    },
    "banner_blindness": {
        "check_field": "ctr",
        "threshold": 0.2,
        "operator": "<",
        "severity": "critical",
        "description": "Your ad isn't getting any clicks. People scroll past it without stopping.",
        "recommendation": "Try a completely different creative — use a real photo, bold text, or a short video instead."
    },
    "weak_hook_performance": {
        "check_field": "ctr",
        "threshold": 0.8,
        "operator": "<",
        "severity": "high",
        "description": "Your ad gets views but few clicks. The first thing people see isn't compelling enough.",
        "recommendation": "Make the first thing people see more eye-catching — try a bold question or surprising fact."
    },
    "weak_hook_video": {
        "check_field": "hook_rating",
        "threshold": "Weak",
        "operator": "==",
        "severity": "high",
        "description": "The opening of your video doesn't grab attention. Most people skip within 3 seconds.",
        "recommendation": "Start your video with movement, a question, or something unexpected to stop the scroll."
    },
    "slow_pacing": {
        "check_field": "pacing_rating",
        "threshold": "Slow",
        "operator": "==",
        "severity": "medium",
        "description": "Your video feels slow. On social media, people expect fast-paced, snappy content.",
        "recommendation": "Cut out slow sections, add quick transitions, and keep the energy up throughout."
    },
}


# =============================================================================
# DEEP ANALYSIS FUNCTIONS
# =============================================================================

def analyze_creative_deeply(creative: Dict[str, Any]) -> DeepCreativeReport:
    """
    Perform deep analysis on a single creative.
    
    Args:
        creative: Creative data dictionary with metrics and metadata
        
    Returns:
        DeepCreativeReport with all detected issues
    """
    # Try multiple field names for ID and name
    creative_id = (
        creative.get("fb_ad_id") or 
        creative.get("ad_id") or 
        creative.get("id") or 
        "unknown"
    )
    creative_name = (
        creative.get("name") or 
        creative.get("ad_name") or 
        creative.get("title") or 
        "Unnamed Creative"
    )
    
    report = DeepCreativeReport(
        creative_id=creative_id,
        creative_name=creative_name,
    )
    
    issues_found = []
    total_severity_weight = 0
    severity_weights = {"critical": 40, "high": 25, "medium": 15, "low": 5}
    
    # --- ZERO IMPRESSIONS CHECK ---
    # Check directly first, then infer
    impressions = creative.get("impressions")
    if impressions is None:
        impressions = _infer_field_value(creative, "impressions")
    
    # If impressions is explicitly 0 (not None), we have data but no delivery yet.
    # In this case, we MUST NOT run performance rules (like CTR < 0.2%) because they will false-flag.
    is_zero_impressions = (impressions is not None and int(impressions) == 0)

    # Check each rule
    for rule_name, rule in CREATIVE_ISSUE_RULES.items():
        # SKIP performance rules if we have zero impressions
        if is_zero_impressions and rule.get("check_field") in ["ctr", "cpc", "roas", "cpa"]:
             continue

        field_name = rule["check_field"]
        value = creative.get(field_name)
        
        if value is None:
            # Infer from related fields if possible
            value = _infer_field_value(creative, field_name)
        
        if value is None:
            continue
            
        threshold = rule["threshold"]
        operator = rule["operator"]
        
        triggered = False
        if operator == "<" and value < threshold:
            triggered = True
        elif operator == ">" and value > threshold:
            triggered = True
        elif operator == "==" and rule.get("check_false"):
            triggered = not value
        elif operator == "==" and value == threshold:
            triggered = True
        
        if triggered:
            issue = CreativeIssue(
                creative_id=creative_id,
                issue_type=rule_name,
                severity=rule["severity"],
                description=rule["description"],
                recommendation=rule["recommendation"],
                confidence=0.8,
            )
            issues_found.append(issue)
            total_severity_weight += severity_weights.get(rule["severity"], 10)
    
    # Add explicit issue for Zero Impressions so user knows why no performance analysis shows
    if is_zero_impressions:
        issue = CreativeIssue(
            creative_id=creative_id,
            issue_type="insufficient_data",
            severity="info",
            description="Ad has 0 impressions. Performance analysis skipped.",
            recommendation="Wait for ad delivery to start before analyzing performance.",
            confidence=1.0,
        )
        issues_found.append(issue)

    # Calculate quality score
    report.issues = issues_found
    report.quality_score = max(0, 100 - total_severity_weight)
    report.improvement_priority = total_severity_weight
    
    # Generate summary
    if issues_found:
        high_issues = [i for i in issues_found if i.severity in ("high", "critical")]
        report.summary = (
            f"Found {len(issues_found)} issue(s) "
            f"({len(high_issues)} high priority). "
            f"Quality score: {report.quality_score}/100"
        )
    else:
        report.summary = "Creative quality is good. No major issues detected."
    
    return report


def _infer_field_value(creative: Dict[str, Any], field_name: str) -> Optional[Any]:
    """Infer field values from related data when not directly available."""
    # Map alternative field names
    field_mappings = {
        "image_quality": ["quality_score", "visual_score", "image_score", "ai_visual_score"],
        "hook_score": ["attention_score", "engagement_predicted"],
        "hook_rating": ["ai_hook_rating"],
        "pacing_rating": ["ai_pacing_rating"],
        "has_cta": ["cta_present", "has_call_to_action"],
        "video_quality_score": ["video_score", "video_quality", "ai_visual_score"],
        "frequency": ["avg_frequency", "impression_frequency"],
        "ctr": ["click_through_rate", "c_t_r"],
        "impressions": ["formatted_impressions", "views"]
    }
    
    alternatives = field_mappings.get(field_name, [])
    for alt in alternatives:
        if alt in creative:
            return creative[alt]
    
    return None


# =============================================================================
# MAIN NODE FUNCTION
# =============================================================================

async def deep_creative_analysis_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """
    Deep creative analysis node for the ReAct loop.
    
    This is triggered as a follow-up action when CTR or creative issues are detected.
    
    Args:
        state: Agent state with creatives data
        
    Returns:
        State update with deep_creative_analysis results
    """
    logger.info("🔍 [DEEP CREATIVE ANALYSIS] Starting detailed creative analysis...")
    
    creatives = state.get("creatives", [])
    
    if not creatives:
        logger.warning("🔍 [DEEP CREATIVE] No creatives found in state")
        return {
            "deep_creative_analysis": {
                "status": "no_data",
                "message": "No creatives available for deep analysis",
                "reports": [],
            }
        }
    
    logger.info(f"🔍 [DEEP CREATIVE] Analyzing {len(creatives)} creative(s)...")
    
    # Analyze each creative
    reports = []
    for creative in creatives:
        report = analyze_creative_deeply(creative)
        reports.append(report.to_dict())
        
        if report.issues:
            logger.info(f"   🔍 Creative '{report.creative_name}': "
                       f"{len(report.issues)} issues, score={report.quality_score}")
    
    # Sort by priority (most urgent first)
    reports.sort(key=lambda x: x["improvement_priority"], reverse=True)
    
    # Generate overall summary
    total_issues = sum(len(r["issues"]) for r in reports)
    low_quality_count = sum(1 for r in reports if r["quality_score"] < 60)
    
    overall_summary = {
        "total_creatives_analyzed": len(creatives),
        "total_issues_found": total_issues,
        "creatives_needing_attention": low_quality_count,
        "top_issues": _get_top_issues(reports),
        "priority_actions": _get_priority_actions(reports),
    }
    
    logger.info(f"🔍 [DEEP CREATIVE] Analysis complete: "
               f"{total_issues} issues across {len(creatives)} creatives")
    
    return {
        "deep_creative_analysis": {
            "status": "complete",
            "overall_summary": overall_summary,
            "reports": reports,
        }
    }


def _get_top_issues(reports: List[Dict]) -> List[str]:
    """Extract top recurring issues across all creatives."""
    issue_counts = {}
    for report in reports:
        for issue in report.get("issues", []):
            issue_type = issue.get("type")
            issue_counts[issue_type] = issue_counts.get(issue_type, 0) + 1
    
    # Sort by count and return top 3
    sorted_issues = sorted(issue_counts.items(), key=lambda x: x[1], reverse=True)
    return [issue[0] for issue in sorted_issues[:3]]


def _get_priority_actions(reports: List[Dict]) -> List[str]:
    """Generate prioritized action items."""
    actions = []
    
    # Get unique high/critical recommendations
    seen_recommendations = set()
    for report in reports:
        for issue in report.get("issues", []):
            if issue.get("severity") in ("high", "critical"):
                rec = issue.get("recommendation", "")
                if rec and rec not in seen_recommendations:
                    seen_recommendations.add(rec)
                    actions.append(rec)
    
    return actions[:5]  # Top 5 priority actions


# =============================================================================
# SYNC VERSION FOR NON-ASYNC CONTEXTS
# =============================================================================

def deep_creative_analysis_sync(creatives: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Synchronous version of deep creative analysis.
    
    Can be called directly without async context.
    """
    if not creatives:
        return {"status": "no_data", "reports": []}
    
    reports = [analyze_creative_deeply(c).to_dict() for c in creatives]
    reports.sort(key=lambda x: x["improvement_priority"], reverse=True)
    
    return {
        "status": "complete",
        "reports": reports,
        "total_issues": sum(len(r["issues"]) for r in reports),
    }
