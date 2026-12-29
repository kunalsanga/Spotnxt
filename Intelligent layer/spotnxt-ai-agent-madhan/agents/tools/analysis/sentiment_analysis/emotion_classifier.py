# agents/tools/analysis/sentiment_analysis/emotion_classifier.py
"""
7-Emotion Business Classification for Spotnxt Sentiment Analysis.

Maps DeepScores and categories to actionable business emotions:
- 🟢 Green Zone: Desire, Trust (positive opportunities)
- 🟡 Yellow Zone: Curiosity, Skepticism (engagement opportunities)
- 🔴 Red Zone: Frustration, Betrayal, Contempt (crisis management)

Each emotion comes with specific actionable advice.
"""

import re
import logging
from typing import Dict, Any, List, Optional
from dataclasses import dataclass
from enum import Enum

logger = logging.getLogger(__name__)


# =============================================================================
# EMOTION DEFINITIONS
# =============================================================================

class EmotionZone(str, Enum):
    GREEN = "green"
    YELLOW = "yellow"
    RED = "red"


@dataclass
class Emotion:
    name: str
    zone: EmotionZone
    icon: str
    action: str
    urgency: int  # 1-5 (5 = most urgent)


EMOTIONS = {
    "desire": Emotion(
        name="Desire",
        zone=EmotionZone.GREEN,
        icon="💚",
        action="Hot Lead. Reply with link immediately.",
        urgency=4
    ),
    "trust": Emotion(
        name="Trust",
        zone=EmotionZone.GREEN,
        icon="✅",
        action="Social Proof. Pin this comment.",
        urgency=2
    ),
    "curiosity": Emotion(
        name="Curiosity",
        zone=EmotionZone.YELLOW,
        icon="🤔",
        action="Warm Lead. Answer the question.",
        urgency=3
    ),
    "skepticism": Emotion(
        name="Skepticism",
        zone=EmotionZone.YELLOW,
        icon="⚠️",
        action="Objection. Reply with facts/proof.",
        urgency=3
    ),
    "frustration": Emotion(
        name="Frustration",
        zone=EmotionZone.RED,
        icon="😤",
        action="Service Issue. Check logistics partner.",
        urgency=4
    ),
    "betrayal": Emotion(
        name="Betrayal",
        zone=EmotionZone.RED,
        icon="💔",
        action="Product Crisis. Pause ad if high volume.",
        urgency=5
    ),
    "contempt": Emotion(
        name="Contempt",
        zone=EmotionZone.RED,
        icon="🚨",
        action="Toxic. Hide comment or address publicly.",
        urgency=5
    )
}


# =============================================================================
# KEYWORD DETECTION
# =============================================================================

# Purchase intent keywords (multiple languages)
BUY_KEYWORDS = {
    'buy', 'buying', 'purchase', 'order', 'ordering', 'want', 'need',
    'price', 'cost', 'how much', 'link', 'website', 'available', 'stock',
    'ship to', 'deliver to', 'cod', 'payment', 'pay',
    # Spanish
    'comprar', 'precio', 'costo', 'cuanto', 'enlace',
    # Hindi transliterated
    'khareedna', 'kitna', 'price kya', 'link do', 'kaise order'
}

# Past tense positive (trust signals)
TRUST_KEYWORDS = {
    'ordered', 'bought', 'received', 'delivered', 'works', 'working',
    'love it', 'loved it', 'amazing', 'perfect', 'excellent', 'best',
    'recommend', 'recommended', 'genuine', 'original', 'authentic',
    'quality', 'satisfied', 'happy', 'glad'
}

# Skepticism keywords
SKEPTIC_KEYWORDS = {
    'fake', 'scam', 'fraud', 'dropshipping', 'dropship', 'aliexpress',
    'alibaba', 'cheap', 'copy', 'replica', 'knockoff', 'dont trust',
    "don't trust", 'suspicious', 'sketchy', 'legit', 'real', 'legitimate'
}

# Scam/Contempt keywords (high severity)
CONTEMPT_KEYWORDS = {
    'scam', 'fraud', 'fraudulent', 'cheater', 'liar', 'liars', 'steal',
    'stolen', 'money back', 'refund', 'lawsuit', 'sue', 'report', 'reported',
    'police', 'consumer court', 'legal action', 'block', 'blocked me',
    'never received', 'never arrived', 'fake company', 'beware', 'warning'
}

# Shipping/logistics keywords
SHIPPING_KEYWORDS = {
    'shipping', 'delivery', 'shipped', 'deliver', 'courier', 'tracking',
    'track', 'delayed', 'delay', 'late', 'waiting', 'waited', 'arrived',
    'damaged', 'broken', 'package', 'parcel', 'lost', 'missing'
}

# Quality issue keywords
QUALITY_KEYWORDS = {
    'quality', 'broke', 'broken', 'defective', 'defect', 'doesnt work',
    "doesn't work", 'not working', 'stopped working', 'cheap quality',
    'poor quality', 'bad quality', 'waste', 'garbage', 'trash', 'junk',
    'different from', 'not as shown', 'false advertising', 'misleading'
}


def _contains_keywords(text: str, keywords: set) -> bool:
    """Check if text contains any of the keywords."""
    text_lower = text.lower()
    for keyword in keywords:
        if keyword in text_lower:
            return True
    return False


def _is_question(text: str) -> bool:
    """Check if the text is a question."""
    return '?' in text or any(
        text.lower().strip().startswith(w) 
        for w in ['how', 'what', 'where', 'when', 'why', 'is', 'can', 'do', 'does', 'will']
    )


# =============================================================================
# EMOTION CLASSIFICATION
# =============================================================================

def classify_emotion(comment: Dict[str, Any]) -> Dict[str, Any]:
    """
    Classify a single comment into one of 7 business emotions.
    
    Classification logic:
    1. Score > 0 + Buy keywords → Desire
    2. Score > 0.5 + Past tense positives → Trust
    3. Score ~0 + Question → Curiosity
    4. Score < 0 + Skeptic keywords → Skepticism
    5. Score < 0 + Shipping category → Frustration
    6. Score < 0 + Quality category → Betrayal
    7. Score < -0.8 + Scam keywords → Contempt
    
    Special: Sarcasm detection override
    """
    s_score = float(comment.get("s_score") or 0)
    category = comment.get("category", "Irrelevant")
    sarcasm = comment.get("sarcasm", False)
    message = comment.get("message", "")
    
    # Sarcasm override: Positive words but negative intent
    if sarcasm and s_score > 0:
        # Flip to contempt zone
        return {
            "emotion": "contempt",
            **EMOTIONS["contempt"].__dict__
        }
    
    # ===== RED ZONE (Most Urgent) =====
    
    # Contempt: Very negative + scam keywords
    if s_score < -0.8 or _contains_keywords(message, CONTEMPT_KEYWORDS):
        return {
            "emotion": "contempt",
            **EMOTIONS["contempt"].__dict__
        }
    
    # Betrayal: Negative + Quality issues
    if s_score < 0 and (category == "Quality" or _contains_keywords(message, QUALITY_KEYWORDS)):
        return {
            "emotion": "betrayal",
            **EMOTIONS["betrayal"].__dict__
        }
    
    # Frustration: Negative + Shipping issues
    if s_score < 0 and (category == "Shipping" or _contains_keywords(message, SHIPPING_KEYWORDS)):
        return {
            "emotion": "frustration",
            **EMOTIONS["frustration"].__dict__
        }
    
    # ===== YELLOW ZONE =====
    
    # Skepticism: Negative + Skeptic keywords
    if s_score < 0 and _contains_keywords(message, SKEPTIC_KEYWORDS):
        return {
            "emotion": "skepticism",
            **EMOTIONS["skepticism"].__dict__
        }
    
    # Curiosity: Neutral-ish + Question
    if -0.3 <= s_score <= 0.3 and _is_question(message):
        return {
            "emotion": "curiosity",
            **EMOTIONS["curiosity"].__dict__
        }
    
    # ===== GREEN ZONE =====
    
    # Desire: Positive + Buy intent
    if s_score > 0 and (category == "Lead" or _contains_keywords(message, BUY_KEYWORDS)):
        return {
            "emotion": "desire",
            **EMOTIONS["desire"].__dict__
        }
    
    # Trust: Highly positive + Past tense positives
    if s_score > 0.5 and (category == "Praise" or _contains_keywords(message, TRUST_KEYWORDS)):
        return {
            "emotion": "trust",
            **EMOTIONS["trust"].__dict__
        }
    
    # ===== FALLBACK =====
    
    # Positive but no specific signal → Trust (mild)
    if s_score > 0.3:
        return {
            "emotion": "trust",
            **EMOTIONS["trust"].__dict__
        }
    
    # Negative but no specific category → Skepticism
    if s_score < -0.3:
        return {
            "emotion": "skepticism",
            **EMOTIONS["skepticism"].__dict__
        }
    
    # Neutral → Curiosity if question, else skip
    if _is_question(message):
        return {
            "emotion": "curiosity",
            **EMOTIONS["curiosity"].__dict__
        }
    
    # Default: No strong emotion detected
    return {
        "emotion": "neutral",
        "name": "Neutral",
        "zone": "neutral",
        "icon": "➖",
        "action": "No action required.",
        "urgency": 1
    }


def classify_emotions_batch(comments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Classify emotions for a batch of comments.
    Adds 'emotion_data' field to each comment.
    """
    for comment in comments:
        emotion = classify_emotion(comment)
        comment["emotion_data"] = emotion
    
    return comments


# =============================================================================
# EMOTION AGGREGATION
# =============================================================================

def aggregate_emotion_breakdown(comments: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Aggregate emotions across all comments.
    Returns counts and percentages per emotion/zone.
    """
    # Initialize counters
    emotion_counts = {e: 0 for e in EMOTIONS.keys()}
    emotion_counts["neutral"] = 0
    
    zone_counts = {
        "green": 0,
        "yellow": 0,
        "red": 0,
        "neutral": 0
    }
    
    # Count emotions
    for comment in comments:
        emotion_data = comment.get("emotion_data", {})
        emotion = emotion_data.get("emotion", "neutral")
        zone = emotion_data.get("zone", "neutral")
        
        if emotion in emotion_counts:
            emotion_counts[emotion] += 1
        
        if zone in zone_counts:
            zone_counts[zone] += 1
    
    total = len(comments) if comments else 1
    
    # Calculate percentages
    emotion_percentages = {
        k: round(v / total * 100, 1) for k, v in emotion_counts.items()
    }
    zone_percentages = {
        k: round(v / total * 100, 1) for k, v in zone_counts.items()
    }
    
    return {
        "emotion_counts": emotion_counts,
        "emotion_percentages": emotion_percentages,
        "zone_counts": zone_counts,
        "zone_percentages": zone_percentages,
        "dominant_emotion": max(emotion_counts, key=emotion_counts.get),
        "dominant_zone": max(zone_counts, key=zone_counts.get)
    }


def get_urgent_actions(comments: List[Dict[str, Any]], max_items: int = 10) -> List[Dict[str, Any]]:
    """
    Get comments requiring urgent action, sorted by urgency.
    """
    urgent = []
    
    for comment in comments:
        emotion_data = comment.get("emotion_data", {})
        urgency = emotion_data.get("urgency", 1)
        
        if urgency >= 4:  # High urgency
            urgent.append({
                "comment_id": comment.get("comment_id"),
                "message": comment.get("message", "")[:200],
                "emotion": emotion_data.get("emotion"),
                "zone": emotion_data.get("zone"),
                "action": emotion_data.get("action"),
                "urgency": urgency,
                "deep_score": comment.get("deep_score", 0),
                "like_count": comment.get("like_count", 0)
            })
    
    # Sort by urgency (highest first), then by deep_score (most negative first)
    urgent.sort(key=lambda x: (-x["urgency"], x.get("deep_score", 0)))
    
    return urgent[:max_items]


def generate_recommendations(breakdown: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Generate actionable recommendations based on emotion breakdown.
    """
    recommendations = []
    zone_counts = breakdown.get("zone_counts", {})
    emotion_counts = breakdown.get("emotion_counts", {})
    
    # Red zone alerts
    red_count = zone_counts.get("red", 0)
    if red_count > 0:
        if emotion_counts.get("contempt", 0) > 0:
            recommendations.append({
                "priority": "critical",
                "icon": "🚨",
                "title": "Scam Accusations Detected",
                "description": f"{emotion_counts.get('contempt', 0)} comments contain scam/fraud accusations.",
                "action": "Review these comments immediately. Hide spam or address concerns publicly."
            })
        
        if emotion_counts.get("betrayal", 0) > 0:
            recommendations.append({
                "priority": "critical",
                "icon": "💔",
                "title": "Product Quality Crisis",
                "description": f"{emotion_counts.get('betrayal', 0)} comments report quality issues.",
                "action": "Check product batch. Consider pausing ad if volume is high."
            })
        
        if emotion_counts.get("frustration", 0) > 0:
            recommendations.append({
                "priority": "high",
                "icon": "📦",
                "title": "Shipping/Delivery Issues",
                "description": f"{emotion_counts.get('frustration', 0)} comments mention delivery problems.",
                "action": "Contact logistics partner. Update customers on delays."
            })
    
    # Yellow zone opportunities
    if emotion_counts.get("curiosity", 0) > 0:
        recommendations.append({
            "priority": "medium",
            "icon": "💬",
            "title": "Unanswered Questions",
            "description": f"{emotion_counts.get('curiosity', 0)} comments are asking questions.",
            "action": "Reply to these questions to convert warm leads."
        })
    
    if emotion_counts.get("skepticism", 0) > 0:
        recommendations.append({
            "priority": "medium",
            "icon": "🛡️",
            "title": "Trust Concerns",
            "description": f"{emotion_counts.get('skepticism', 0)} comments show skepticism.",
            "action": "Reply with social proof, testimonials, or guarantees."
        })
    
    # Green zone actions
    if emotion_counts.get("desire", 0) > 0:
        recommendations.append({
            "priority": "high",
            "icon": "🎯",
            "title": "Hot Leads Detected",
            "description": f"{emotion_counts.get('desire', 0)} comments show purchase intent.",
            "action": "Reply immediately with purchase link or DM."
        })
    
    if emotion_counts.get("trust", 0) > 5:
        recommendations.append({
            "priority": "low",
            "icon": "⭐",
            "title": "Social Proof Available",
            "description": f"{emotion_counts.get('trust', 0)} positive testimonials found.",
            "action": "Pin top positive comments. Use in future ad creatives."
        })
    
    return recommendations
