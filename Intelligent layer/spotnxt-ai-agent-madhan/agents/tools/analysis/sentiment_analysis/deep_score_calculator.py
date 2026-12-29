# agents/tools/analysis/sentiment_analysis/deep_score_calculator.py
"""
DeepScore Formula Implementation for Spotnxt Sentiment Analysis.

Formula: DeepScore = S × I × E × log(1 + L + R)

Where:
- S = Sentiment score (-1.0 to +1.0)
- I = Intent weight (0.1 to 3.0)
- E = Evidence multiplier (1.0 or 1.5 if negative + attachment)
- L = Like count
- R = Reply count (comment_count)

This formula solves the "Viral Distortion" problem by using logarithms
to dampen the effect of viral posts (10k likes doesn't break the scale).
"""

import math
import logging
from typing import Dict, Any, List
from datetime import datetime, timezone
from collections import defaultdict

logger = logging.getLogger(__name__)


# =============================================================================
# CORE FORMULA
# =============================================================================

def calculate_deep_score(comment: Dict[str, Any]) -> float:
    """
    Calculate the DeepScore for a single comment.
    
    DeepScore = S × I × E × log(1 + L + R)
    
    Returns a float representing business impact.
    Positive scores = positive impact, Negative = negative impact.
    """
    # Extract components
    s_score = float(comment.get("s_score") or 0)
    intent_weight = float(comment.get("intent_weight", 1.0))
    like_count = int(comment.get("like_count") or 0)
    reply_count = int(comment.get("comment_count") or 0)
    has_attachment = comment.get("has_attachment", False)
    
    # Evidence multiplier: 1.5 if negative sentiment + visual evidence
    # (photos of broken products are viral poison)
    if s_score < 0 and has_attachment:
        evidence_multiplier = 1.5
    else:
        evidence_multiplier = 1.0
    
    # Viral dampening factor: log(1 + likes + replies)
    # This prevents a 10k-like comment from completely dominating the score
    viral_factor = math.log(1 + like_count + reply_count)
    
    # Final formula
    deep_score = s_score * intent_weight * evidence_multiplier * viral_factor
    
    return round(deep_score, 4)


def calculate_deep_scores_batch(comments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Calculate DeepScores for a batch of comments.
    Adds 'deep_score' field to each comment.
    """
    for comment in comments:
        comment["deep_score"] = calculate_deep_score(comment)
    
    return comments


# =============================================================================
# AGGREGATE METRICS
# =============================================================================

def calculate_ad_health_score(comments: List[Dict[str, Any]]) -> int:
    """
    Calculate overall Ad Health Score (0-100) from DeepScores.
    
    Methodology:
    1. Calculate average DeepScore
    2. Normalize to 0-100 scale
    3. Penalize for critical issues
    """
    if not comments:
        return 100  # No comments = neutral
    
    # Get all deep scores
    deep_scores = [c.get("deep_score", 0) for c in comments]
    
    # Calculate average
    avg_score = sum(deep_scores) / len(deep_scores)
    
    # Normalize: DeepScore typically ranges from -10 to +10
    # Map to 0-100: score = 50 + (avg_score * 5)
    normalized = 50 + (avg_score * 5)
    
    # Count critical issues (intent_weight = 3.0, negative sentiment)
    critical_count = sum(
        1 for c in comments 
        if c.get("intent_weight", 1.0) >= 3.0 and c.get("s_score", 0) < 0
    )
    
    # Penalty: -5 points per critical issue (up to 25 points)
    penalty = min(critical_count * 5, 25)
    
    # Final score (bounded 0-100)
    health_score = max(0, min(100, int(normalized - penalty)))
    
    return health_score


def calculate_controversy_index(comments: List[Dict[str, Any]]) -> float:
    """
    Calculate the Controversy Index (Standard Deviation of Sentiment).
    
    High deviation = Polarizing Content (Viral but risky)
    Low deviation = Consistent sentiment (stable)
    
    Returns: 0.0 to 1.0 (normalized)
    """
    if len(comments) < 2:
        return 0.0
    
    scores = [c.get("s_score", 0) for c in comments]
    
    # Calculate mean
    mean = sum(scores) / len(scores)
    
    # Calculate variance
    variance = sum((s - mean) ** 2 for s in scores) / len(scores)
    
    # Standard deviation
    std_dev = math.sqrt(variance)
    
    # Normalize: max possible std_dev for -1 to 1 range is 1.0
    # Scale to 0-1 for easier interpretation
    controversy = min(std_dev, 1.0)
    
    return round(controversy, 3)


def calculate_time_weighted_score(
    comments: List[Dict[str, Any]], 
    decay_days: int = 7
) -> float:
    """
    Calculate sentiment with time-decay weighting.
    Recent comments have more weight than older ones.
    
    Weight = e^(-days_old / decay_days)
    """
    if not comments:
        return 0.0
    
    now = datetime.now(timezone.utc)
    weighted_sum = 0.0
    weight_total = 0.0
    
    for comment in comments:
        created_time = comment.get("created_time")
        s_score = comment.get("s_score", 0)
        
        # Calculate age in days
        if created_time:
            try:
                if isinstance(created_time, str):
                    created = datetime.fromisoformat(created_time.replace('Z', '+00:00'))
                else:
                    created = created_time
                
                age_days = (now - created).days
            except Exception:
                age_days = decay_days  # Default if parsing fails
        else:
            age_days = decay_days
        
        # Time decay weight
        weight = math.exp(-age_days / decay_days)
        
        weighted_sum += s_score * weight
        weight_total += weight
    
    if weight_total == 0:
        return 0.0
    
    return round(weighted_sum / weight_total, 3)


def calculate_category_breakdown(comments: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """
    Aggregate sentiment by category for aspect-based analysis.
    
    Returns:
    {
        "Price": {"count": 10, "avg_sentiment": -0.3, "avg_score": -1.2},
        "Shipping": {"count": 5, "avg_sentiment": -0.7, "avg_score": -4.5},
        ...
    }
    """
    categories = defaultdict(lambda: {"count": 0, "sentiments": [], "scores": []})
    
    for comment in comments:
        category = comment.get("category", "Irrelevant")
        s_score = comment.get("s_score", 0)
        deep_score = comment.get("deep_score", 0)
        
        categories[category]["count"] += 1
        categories[category]["sentiments"].append(s_score)
        categories[category]["scores"].append(deep_score)
    
    # Calculate averages
    result = {}
    for category, data in categories.items():
        count = data["count"]
        avg_sentiment = sum(data["sentiments"]) / count if count else 0
        avg_score = sum(data["scores"]) / count if count else 0
        
        result[category] = {
            "count": count,
            "avg_sentiment": round(avg_sentiment, 3),
            "avg_deep_score": round(avg_score, 3)
        }
    
    return result


def get_top_issues(comments: List[Dict[str, Any]], limit: int = 5) -> List[Dict[str, Any]]:
    """
    Get top critical issues (most negative DeepScores).
    These are comments requiring immediate attention.
    """
    # Filter to negative scores only
    negative = [c for c in comments if c.get("deep_score", 0) < 0]
    
    # Sort by deep_score (most negative first)
    sorted_issues = sorted(negative, key=lambda x: x.get("deep_score", 0))
    
    # Return top N with essential fields
    return [
        {
            "comment_id": c.get("comment_id"),
            "message": c.get("message", "")[:200],
            "deep_score": c.get("deep_score"),
            "category": c.get("category"),
            "s_score": c.get("s_score"),
            "intent_weight": c.get("intent_weight"),
            "like_count": c.get("like_count", 0)
        }
        for c in sorted_issues[:limit]
    ]


def get_top_positive(comments: List[Dict[str, Any]], limit: int = 5) -> List[Dict[str, Any]]:
    """
    Get top positive comments (social proof, testimonials).
    These can be pinned or highlighted.
    """
    # Filter to positive scores only
    positive = [c for c in comments if c.get("deep_score", 0) > 0]
    
    # Sort by deep_score (most positive first)
    sorted_positive = sorted(positive, key=lambda x: x.get("deep_score", 0), reverse=True)
    
    return [
        {
            "comment_id": c.get("comment_id"),
            "message": c.get("message", "")[:200],
            "deep_score": c.get("deep_score"),
            "category": c.get("category"),
            "s_score": c.get("s_score"),
            "like_count": c.get("like_count", 0)
        }
        for c in sorted_positive[:limit]
    ]


def calculate_sentiment_trend(comments: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Detect sentiment trend over time.
    Returns direction and magnitude of change.
    """
    if len(comments) < 10:
        return {"direction": "stable", "change": 0.0, "data_points": len(comments)}
    
    # Sort by created_time
    sorted_comments = sorted(
        [c for c in comments if c.get("created_time")],
        key=lambda x: x.get("created_time", "")
    )
    
    if len(sorted_comments) < 10:
        return {"direction": "stable", "change": 0.0, "data_points": len(sorted_comments)}
    
    # Split into first half and second half
    mid = len(sorted_comments) // 2
    first_half = sorted_comments[:mid]
    second_half = sorted_comments[mid:]
    
    # Calculate average sentiment for each half
    avg_first = sum(c.get("s_score", 0) for c in first_half) / len(first_half)
    avg_second = sum(c.get("s_score", 0) for c in second_half) / len(second_half)
    
    # Calculate change
    change = avg_second - avg_first
    
    # Determine direction
    if change > 0.1:
        direction = "improving"
    elif change < -0.1:
        direction = "declining"
    else:
        direction = "stable"
    
    return {
        "direction": direction,
        "change": round(change, 3),
        "first_half_avg": round(avg_first, 3),
        "second_half_avg": round(avg_second, 3),
        "data_points": len(sorted_comments)
    }


# =============================================================================
# MAIN AGGREGATOR
# =============================================================================

def calculate_all_metrics(comments: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Calculate all sentiment metrics for a set of comments.
    Main entry point for the scoring pipeline.
    """
    if not comments:
        return {
            "ad_health_score": 100,
            "controversy_index": 0.0,
            "time_weighted_sentiment": 0.0,
            "category_breakdown": {},
            "top_issues": [],
            "top_positive": [],
            "sentiment_trend": {"direction": "stable", "change": 0.0},
            "comment_count": 0
        }
    
    # First, calculate deep scores for all comments
    comments_with_scores = calculate_deep_scores_batch(comments)
    
    return {
        "ad_health_score": calculate_ad_health_score(comments_with_scores),
        "controversy_index": calculate_controversy_index(comments_with_scores),
        "time_weighted_sentiment": calculate_time_weighted_score(comments_with_scores),
        "category_breakdown": calculate_category_breakdown(comments_with_scores),
        "top_issues": get_top_issues(comments_with_scores),
        "top_positive": get_top_positive(comments_with_scores),
        "sentiment_trend": calculate_sentiment_trend(comments_with_scores),
        "comment_count": len(comments_with_scores),
        "analyzed_comments": comments_with_scores
    }
