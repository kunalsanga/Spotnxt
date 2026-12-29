# agents/tools/analysis/sentiment_analysis/demo_data.py
"""
Demo/mock data for testing sentiment analysis without Meta API.
Contains realistic sample comments covering all 7 emotions.
"""

from typing import List, Dict, Any
from datetime import datetime, timedelta
import random


def generate_demo_comments(count: int = 50) -> List[Dict[str, Any]]:
    """
    Generate realistic demo comments for testing sentiment analysis.
    Covers all 7 emotion types with varied engagement levels.
    """
    
    base_time = datetime.utcnow()
    
    # Realistic comment templates by emotion type
    DEMO_COMMENTS = [
        # 🟢 DESIRE (Purchase Intent - Hot Leads)
        {"message": "How much does this cost?", "category": "Lead", "emotion": "desire", "s_score": 0.4},
        {"message": "Where can I buy this? Link please! 🙏", "category": "Lead", "emotion": "desire", "s_score": 0.5},
        {"message": "I need this! Is it available in blue?", "category": "Lead", "emotion": "desire", "s_score": 0.6},
        {"message": "Price? And do you ship to Dubai?", "category": "Lead", "emotion": "desire", "s_score": 0.3},
        {"message": "Take my money! Where's the link??", "category": "Lead", "emotion": "desire", "s_score": 0.7},
        {"message": "Can I pay COD? Want to order today", "category": "Lead", "emotion": "desire", "s_score": 0.5},
        {"message": "Is this still available? I want 2!", "category": "Lead", "emotion": "desire", "s_score": 0.6},
        
        # 🟢 TRUST (Testimonials - Social Proof)
        {"message": "Ordered last week, already arrived! Quality is amazing 👏", "category": "Praise", "emotion": "trust", "s_score": 0.9},
        {"message": "Best purchase I made this year. Highly recommend!", "category": "Praise", "emotion": "trust", "s_score": 0.95},
        {"message": "I was skeptical but it actually works perfectly", "category": "Praise", "emotion": "trust", "s_score": 0.8},
        {"message": "Third time ordering from them. Never disappointed 💯", "category": "Praise", "emotion": "trust", "s_score": 0.85},
        {"message": "Customer service was excellent. Problem solved in 5 mins!", "category": "Praise", "emotion": "trust", "s_score": 0.8},
        {"message": "Genuine product, exactly as shown. ❤️", "category": "Praise", "emotion": "trust", "s_score": 0.9},
        
        # 🟡 CURIOSITY (Questions - Warm Leads)
        {"message": "Does this work on all skin types?", "category": "Lead", "emotion": "curiosity", "s_score": 0.1},
        {"message": "What's the warranty period? 🤔", "category": "Lead", "emotion": "curiosity", "s_score": 0.0},
        {"message": "Is the app compatible with iPhone?", "category": "Lead", "emotion": "curiosity", "s_score": 0.1},
        {"message": "How long does shipping take to Mumbai?", "category": "Lead", "emotion": "curiosity", "s_score": 0.0},
        {"message": "Can this be used by kids? My son really wants it", "category": "Lead", "emotion": "curiosity", "s_score": 0.2},
        {"message": "What's the difference between basic and pro version?", "category": "Lead", "emotion": "curiosity", "s_score": 0.1},
        
        # 🟡 SKEPTICISM (Doubts - Need Proof)
        {"message": "Looks too good to be true tbh 🤨", "category": "Scam", "emotion": "skepticism", "s_score": -0.3},
        {"message": "Is this a dropshipping product?", "category": "Scam", "emotion": "skepticism", "s_score": -0.2},
        {"message": "Anyone actually received this? Need real reviews", "category": "Scam", "emotion": "skepticism", "s_score": -0.2},
        {"message": "How do we know this isn't just another China product?", "category": "Scam", "emotion": "skepticism", "s_score": -0.4},
        {"message": "Seen this exact thing on AliExpress for half the price 😒", "category": "Scam", "emotion": "skepticism", "s_score": -0.5},
        {"message": "Fake reviews? All the comments sound the same 🙄", "category": "Scam", "emotion": "skepticism", "s_score": -0.4},
        
        # 🔴 FRUSTRATION (Shipping Issues)
        {"message": "Ordered 3 weeks ago, still no tracking update 😤", "category": "Shipping", "emotion": "frustration", "s_score": -0.6},
        {"message": "Why is delivery taking so long? This is ridiculous!", "category": "Shipping", "emotion": "frustration", "s_score": -0.7},
        {"message": "Package shows delivered but I never got it", "category": "Shipping", "emotion": "frustration", "s_score": -0.8},
        {"message": "Been waiting 2 weeks. Customer support not responding", "category": "Shipping", "emotion": "frustration", "s_score": -0.7},
        {"message": "Courier said address wrong but it's correct. Fix this!", "category": "Shipping", "emotion": "frustration", "s_score": -0.6},
        
        # 🔴 BETRAYAL (Quality Issues)
        {"message": "Product broke after 2 days. Cheap quality! 😡", "category": "Quality", "emotion": "betrayal", "s_score": -0.8, "has_attachment": True},
        {"message": "Looks nothing like the video. False advertising!", "category": "Quality", "emotion": "betrayal", "s_score": -0.85},
        {"message": "Color is completely different from what was shown", "category": "Quality", "emotion": "betrayal", "s_score": -0.7},
        {"message": "Stopped working after one week. Waste of money", "category": "Quality", "emotion": "betrayal", "s_score": -0.75, "has_attachment": True},
        {"message": "Material quality is terrible, nothing like premium 🤮", "category": "Quality", "emotion": "betrayal", "s_score": -0.8},
        
        # 🔴 CONTEMPT (Scam Accusations - Critical)
        {"message": "SCAM ALERT! Don't buy from these people!!", "category": "Scam", "emotion": "contempt", "s_score": -0.95},
        {"message": "Fraud company. Never received product, no refund!", "category": "Scam", "emotion": "contempt", "s_score": -0.9, "has_attachment": True},
        {"message": "Reporting to consumer court. Absolute cheaters! 🚨", "category": "Scam", "emotion": "contempt", "s_score": -0.95},
        {"message": "They blocked me after I asked for refund. BEWARE!", "category": "Scam", "emotion": "contempt", "s_score": -0.9},
        {"message": "Fake company, fake product, fake reviews. All fraud!", "category": "Scam", "emotion": "contempt", "s_score": -0.98},
        
        # Neutral/Noise (Low value)
        {"message": "@friend check this out!", "category": "Irrelevant", "emotion": "neutral", "s_score": 0.1},
        {"message": "Nice 👍", "category": "Irrelevant", "emotion": "neutral", "s_score": 0.2},
        {"message": "Following for updates", "category": "Irrelevant", "emotion": "neutral", "s_score": 0.0},
        {"message": "🔥🔥🔥", "category": "Irrelevant", "emotion": "neutral", "s_score": 0.3},
    ]
    
    # Generate comments with realistic metadata
    comments = []
    for i in range(min(count, len(DEMO_COMMENTS) * 2)):
        template = DEMO_COMMENTS[i % len(DEMO_COMMENTS)]
        
        # Random engagement levels based on emotion type
        if template["emotion"] in ["trust", "contempt"]:
            like_count = random.randint(50, 500)  # High visibility
            comment_count = random.randint(5, 30)
        elif template["emotion"] in ["desire", "frustration", "betrayal"]:
            like_count = random.randint(10, 100)
            comment_count = random.randint(1, 10)
        else:
            like_count = random.randint(0, 20)
            comment_count = random.randint(0, 5)
        
        # Random time offset (last 7 days)
        time_offset = timedelta(
            days=random.randint(0, 6),
            hours=random.randint(0, 23),
            minutes=random.randint(0, 59)
        )
        created_time = (base_time - time_offset).isoformat() + "Z"
        
        comment = {
            "id": f"demo_comment_{i+1}",
            "message": template["message"],
            "like_count": like_count,
            "comment_count": comment_count,
            "created_time": created_time,
            "has_attachment": template.get("has_attachment", False),
            "is_hidden": False,
            # Pre-analyzed data (for demo, we skip GPT-4)
            "_demo_s_score": template["s_score"],
            "_demo_category": template["category"],
            "_demo_emotion": template["emotion"]
        }
        
        comments.append(comment)
    
    # Shuffle to mix emotions
    random.shuffle(comments)
    
    return comments


def generate_demo_sentiment_result() -> Dict[str, Any]:
    """
    Generate a complete demo sentiment analysis result.
    This bypasses the full pipeline and returns realistic output.
    """
    from agents.tools.analysis.sentiment_analysis.deep_score_calculator import calculate_all_metrics
    from agents.tools.analysis.sentiment_analysis.emotion_classifier import (
        classify_emotions_batch,
        aggregate_emotion_breakdown,
        get_urgent_actions,
        generate_recommendations
    )
    
    # Generate demo comments
    demo_comments = generate_demo_comments(50)
    
    # Convert demo data to analyzed format
    analyzed_comments = []
    for c in demo_comments:
        analyzed_comments.append({
            "comment_id": c["id"],
            "message": c["message"],
            "like_count": c["like_count"],
            "comment_count": c["comment_count"],
            "created_time": c["created_time"],
            "has_attachment": c["has_attachment"],
            "s_score": c["_demo_s_score"],
            "intent_weight": 3.0 if c["_demo_emotion"] in ["contempt", "betrayal", "frustration"] else (
                2.0 if c["_demo_emotion"] == "desire" else 1.0
            ),
            "category": c["_demo_category"],
            "sarcasm": False,
            "language": "en"
        })
    
    # Calculate metrics
    metrics = calculate_all_metrics(analyzed_comments)
    
    # Classify emotions
    comments_with_emotions = classify_emotions_batch(metrics.get("analyzed_comments", []))
    emotion_breakdown = aggregate_emotion_breakdown(comments_with_emotions)
    urgent_actions = get_urgent_actions(comments_with_emotions)
    recommendations = generate_recommendations(emotion_breakdown)
    
    # Generate alert
    zone_counts = emotion_breakdown.get("zone_counts", {})
    red_count = zone_counts.get("red", 0)
    health_score = metrics.get("ad_health_score", 100)
    
    if red_count > 5 or health_score < 40:
        alert = {
            "severity": "critical",
            "title": "🚨 Critical Sentiment Issues",
            "description": f"{red_count} critical issues detected. Immediate action required.",
            "icon": "🚨"
        }
    elif red_count > 0 or health_score < 60:
        alert = {
            "severity": "warning",
            "title": "⚠️ Sentiment Concerns Detected",
            "description": f"{red_count} issues need attention. Review recommended.",
            "icon": "⚠️"
        }
    else:
        alert = {
            "severity": "success",
            "title": "✅ Positive Sentiment",
            "description": "Overall sentiment is healthy.",
            "icon": "✅"
        }
    
    return {
        "ad_health_score": metrics.get("ad_health_score", 100),
        "controversy_index": metrics.get("controversy_index", 0.0),
        "time_weighted_sentiment": metrics.get("time_weighted_sentiment", 0.0),
        "sentiment_trend": metrics.get("sentiment_trend", {}),
        "emotion_breakdown": emotion_breakdown,
        "dominant_emotion": emotion_breakdown.get("dominant_emotion", "neutral"),
        "dominant_zone": emotion_breakdown.get("dominant_zone", "neutral"),
        "category_breakdown": metrics.get("category_breakdown", {}),
        "urgent_actions": urgent_actions,
        "recommendations": recommendations,
        "top_issues": metrics.get("top_issues", []),
        "top_positive": metrics.get("top_positive", []),
        "stats": {
            "total_comments_fetched": 50,
            "spam_filtered": 0,
            "comments_analyzed": 50,
            "ads_analyzed": 3,
            "posts_with_comments": 3
        },
        "alert": alert,
        "_demo_mode": True
    }
