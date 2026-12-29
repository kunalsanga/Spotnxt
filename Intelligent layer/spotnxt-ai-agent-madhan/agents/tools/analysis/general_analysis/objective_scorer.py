from agents.state import AgentState
from typing import Dict, Any


def extract_issue_type(issue_str: str) -> str:
    issue_lower = issue_str.lower()

    if "cpm" in issue_lower:
        return "cpm"
    if "ctr" in issue_lower:
        return "ctr"
    if "roas" in issue_lower:
        return "roas"
    if "cpa" in issue_lower:
        return "cpa"
    if "frequency" in issue_lower:
        return "frequency"
    if "conversion" in issue_lower:
        return "conversion_rate"

    return "general"


async def calculate_objective_health_score(state: AgentState) -> Dict[str, Any]:
    """
    Calculate objective-weighted health score
    """
    # Preserve entire state
    new_state = dict(state)

    objective_analysis = new_state.get("objective_analysis", [])
    issues = new_state.get("objective_aware_issues", [])

    # Default score
    score = 100

    if objective_analysis:
        penalty = 0

        for issue in issues:
            severity = issue.get("severity", "Warning")
            if severity == "Critical":
                penalty += 20
            elif severity == "Warning":
                penalty += 10

        score = max(0, 100 - penalty)

    new_state["objective_weighted_score"] = score

    return new_state
