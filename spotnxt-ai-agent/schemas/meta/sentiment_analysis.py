# schemas/sentiment_analysis.py
"""
Pydantic models for Sentiment Analysis API responses.
"""

from typing import Dict, Any, List, Optional
from pydantic import BaseModel, Field


class EmotionData(BaseModel):
    """Emotion classification for a comment."""
    emotion: str = Field(..., description="Emotion name: desire, trust, curiosity, skepticism, frustration, betrayal, contempt, neutral")
    name: str = Field(..., description="Display name of the emotion")
    zone: str = Field(..., description="Zone: green, yellow, red, neutral")
    icon: str = Field(..., description="Emoji icon for the emotion")
    action: str = Field(..., description="Recommended action for this emotion")
    urgency: int = Field(..., ge=1, le=5, description="Urgency level 1-5")


class CommentSentiment(BaseModel):
    """Individual comment with sentiment analysis."""
    comment_id: str
    message: str = Field(default="", max_length=500)
    like_count: int = Field(default=0)
    comment_count: int = Field(default=0)
    created_time: Optional[str] = None
    has_attachment: bool = Field(default=False)
    
    # Sentiment data
    s_score: float = Field(..., ge=-1.0, le=1.0, description="Sentiment score")
    intent_weight: float = Field(..., ge=0.1, le=3.0, description="Business intent weight")
    category: str = Field(..., description="Category: Price, Quality, Shipping, Scam, Praise, Lead, Competitor, Irrelevant")
    sarcasm: bool = Field(default=False)
    language: str = Field(default="en")
    
    # Calculated scores
    deep_score: float = Field(default=0.0, description="DeepScore calculated value")
    emotion_data: Optional[EmotionData] = None


class CategoryBreakdown(BaseModel):
    """Sentiment breakdown by category."""
    count: int
    avg_sentiment: float
    avg_deep_score: float


class EmotionBreakdown(BaseModel):
    """Aggregated emotion statistics."""
    emotion_counts: Dict[str, int]
    emotion_percentages: Dict[str, float]
    zone_counts: Dict[str, int]
    zone_percentages: Dict[str, float]
    dominant_emotion: str
    dominant_zone: str


class SentimentTrend(BaseModel):
    """Sentiment direction over time."""
    direction: str = Field(..., description="improving, declining, or stable")
    change: float
    first_half_avg: Optional[float] = None
    second_half_avg: Optional[float] = None
    data_points: int = 0


class UrgentAction(BaseModel):
    """Comment requiring urgent action."""
    comment_id: str
    message: str
    emotion: str
    zone: str
    action: str
    urgency: int
    deep_score: float
    like_count: int


class Recommendation(BaseModel):
    """Actionable recommendation based on sentiment analysis."""
    priority: str = Field(..., description="critical, high, medium, low")
    icon: str
    title: str
    description: str
    action: str


class SentimentAlert(BaseModel):
    """Alert status for sentiment analysis."""
    severity: str = Field(..., description="critical, warning, info, success")
    title: str
    description: str
    icon: str


class SentimentStats(BaseModel):
    """Statistics about the sentiment analysis."""
    total_comments_fetched: int
    spam_filtered: int
    comments_analyzed: int
    ads_analyzed: int
    posts_with_comments: int


class SentimentAnalysisReport(BaseModel):
    """Complete sentiment analysis response."""
    # Summary metrics
    ad_health_score: int = Field(..., ge=0, le=100, description="Overall health score 0-100")
    controversy_index: float = Field(..., ge=0.0, le=1.0, description="Controversy level 0-1")
    time_weighted_sentiment: float = Field(..., ge=-1.0, le=1.0, description="Time-decay weighted sentiment")
    sentiment_trend: SentimentTrend
    
    # Emotion analysis
    emotion_breakdown: EmotionBreakdown
    dominant_emotion: str
    dominant_zone: str
    
    # Category analysis
    category_breakdown: Dict[str, CategoryBreakdown]
    
    # Actionable insights
    urgent_actions: List[UrgentAction]
    recommendations: List[Recommendation]
    top_issues: List[Dict[str, Any]]
    top_positive: List[Dict[str, Any]]
    
    # Stats
    stats: SentimentStats
    
    # Alert
    alert: SentimentAlert
    
    # Optional message (e.g., for empty data)
    message: Optional[str] = None
