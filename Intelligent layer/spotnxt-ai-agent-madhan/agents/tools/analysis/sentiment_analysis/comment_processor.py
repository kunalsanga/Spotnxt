# agents/tools/analysis/sentiment_analysis/comment_processor.py
"""
GPT-4 batch processing for comment sentiment analysis.
Includes spam filtering, language detection, and parent context handling.
"""

import re
import json
import logging
import asyncio
from typing import Dict, Any, List, Optional
from pydantic import BaseModel, Field

from services.llm_api import call_llm_for_json

logger = logging.getLogger(__name__)


# =============================================================================
# SCHEMAS
# =============================================================================

class CommentAnalysis(BaseModel):
    """Schema for GPT-4 output per comment."""
    comment_id: str
    s_score: float = Field(..., ge=-1.0, le=1.0, description="Sentiment score from -1 (negative) to +1 (positive)")
    intent_weight: float = Field(..., ge=0.1, le=3.0, description="Business priority multiplier")
    category: str = Field(..., description="Category: Price, Quality, Shipping, Scam, Praise, Lead, Competitor, Irrelevant")
    sarcasm: bool = Field(default=False, description="True if comment appears sarcastic")
    language: str = Field(default="en", description="ISO 639-1 language code")


# =============================================================================
# SPAM FILTER (Pre-processing to save GPT-4 tokens)
# =============================================================================

# Regex patterns for spam detection
EMOJI_ONLY_PATTERN = re.compile(r'^[\U0001F600-\U0001F64F\U0001F300-\U0001F5FF\U0001F680-\U0001F6FF\U0001F700-\U0001F77F\U0001F780-\U0001F7FF\U0001F800-\U0001F8FF\U0001F900-\U0001F9FF\U0001FA00-\U0001FA6F\U0001FA70-\U0001FAFF\U00002702-\U000027B0\U000024C2-\U0001F251\s]+$')
SINGLE_WORD_PATTERN = re.compile(r'^\s*\w{1,3}\s*$')
TAG_ONLY_PATTERN = re.compile(r'^(@\w+\s*)+$')  # Just tagging friends

# Words that indicate noise (emoji reactions, etc.)
NOISE_INDICATORS = {'nice', 'wow', 'cool', 'lol', 'haha', 'omg', '❤️', '🔥', '👍', '😂', '🙌'}


def is_spam_or_noise(comment: Dict[str, Any]) -> bool:
    """
    Pre-filter comments that are clearly spam or noise.
    Returns True if comment should be skipped.
    """
    message = comment.get("message", "").strip()
    
    # Skip hidden/moderated comments
    if comment.get("is_hidden", False):
        return True
    
    # Empty message
    if not message:
        return True
    
    # Emoji-only comments
    if EMOJI_ONLY_PATTERN.match(message):
        return True
    
    # Single character/word reactions
    if len(message) <= 3 or SINGLE_WORD_PATTERN.match(message):
        # Unless it's a meaningful word
        if message.lower() not in {'yes', 'no', 'how', 'why', 'buy'}:
            return True
    
    # Just tagging someone
    if TAG_ONLY_PATTERN.match(message):
        return True
    
    # Common noise words (alone)
    if message.lower() in NOISE_INDICATORS:
        return True
    
    return False


def filter_spam_comments(comments: List[Dict[str, Any]]) -> tuple[List[Dict[str, Any]], int]:
    """
    Filter out spam/noise comments before GPT-4 processing.
    Returns: (filtered_comments, spam_count)
    """
    filtered = []
    spam_count = 0
    
    for comment in comments:
        if is_spam_or_noise(comment):
            spam_count += 1
        else:
            filtered.append(comment)
    
    if spam_count > 0:
        logger.info(f"🗑️ Filtered {spam_count} spam/noise comments")
    
    return filtered, spam_count


# =============================================================================
# GPT-4 BATCH PROCESSING
# =============================================================================

# System prompt for sentiment analysis
SENTIMENT_SYSTEM_PROMPT = """You are Spotnxt's Ad Comment Auditor. Analyze social media ad comments for business insights.

For each comment, return a JSON object with:
- comment_id: The ID provided
- s_score: Sentiment score from -1.0 (very negative) to +1.0 (very positive)
- intent_weight: Business priority multiplier:
  * 3.0 (Critical): Churn Risk, Scam Accusations, Legal Threats, Product Defects
  * 2.0 (High Value): Purchase Intent ("How much?", "Link?", "Want to buy"), Direct Leads
  * 1.0 (Standard): General Feedback, Support Questions, Neutral Comments
  * 0.1 (Noise): Tagging friends, Simple emoji reactions, Off-topic
- category: One of: Price, Quality, Shipping, Scam, Praise, Lead, Competitor, Irrelevant
- sarcasm: true if the comment appears sarcastic (positive words with negative intent)
- language: ISO 639-1 language code (e.g., "en", "es", "hi")

Scoring guidelines:
- "This is a scam!" → s_score: -0.9, intent_weight: 3.0, category: "Scam"
- "How much does this cost?" → s_score: 0.3, intent_weight: 2.0, category: "Lead"
- "Love it! Already ordered!" → s_score: 0.9, intent_weight: 1.0, category: "Praise"
- "Looks nice 👍" → s_score: 0.4, intent_weight: 0.1, category: "Irrelevant"
- "Been waiting 2 weeks, no delivery" → s_score: -0.7, intent_weight: 3.0, category: "Shipping"

Return ONLY valid JSON array. No explanations."""


def _prepare_batch_prompt(comments: List[Dict[str, Any]], parent_context: Dict[str, str] = None) -> str:
    """Prepare the prompt for GPT-4 batch processing."""
    comment_data = []
    
    for c in comments:
        entry = {
            "id": c.get("id", "unknown"),
            "message": c.get("message", "")[:500],  # Truncate long messages
            "likes": c.get("like_count", 0),
            "has_photo": bool(c.get("attachment", {}).get("media"))
        }
        
        # Add parent context for replies
        parent_id = c.get("parent", {}).get("id") if isinstance(c.get("parent"), dict) else c.get("parent_id")
        if parent_id and parent_context and parent_id in parent_context:
            entry["replying_to"] = parent_context[parent_id][:200]
        
        comment_data.append(entry)
    
    return f"""Analyze these {len(comment_data)} comments and return a JSON array:

{json.dumps(comment_data, indent=2)}

Return ONLY a JSON array of analysis objects."""


async def process_comment_batch(
    comments: List[Dict[str, Any]],
    parent_context: Dict[str, str] = None,
    batch_size: int = 50
) -> List[Dict[str, Any]]:
    """
    Process comments through GPT-4 in batches.
    Returns list of analyzed comments with sentiment data.
    """
    if not comments:
        return []
    
    all_results = []
    
    # Process in batches to avoid token limits
    for i in range(0, len(comments), batch_size):
        batch = comments[i:i + batch_size]
        prompt = _prepare_batch_prompt(batch, parent_context)
        
        try:
            # Call GPT-4 with JSON mode
            response = await call_llm_for_json(prompt, model_type='fast')
            
            if not response:
                logger.warning(f"⚠️ GPT-4 returned empty response for batch {i // batch_size + 1}")
                # Return default analysis for failed batch
                for c in batch:
                    all_results.append({
                        "comment_id": c.get("id"),
                        "s_score": 0.0,
                        "intent_weight": 1.0,
                        "category": "Irrelevant",
                        "sarcasm": False,
                        "language": "en",
                        "_error": "GPT-4 processing failed"
                    })
                continue
            
            # Handle response format (might be list or dict with 'comments' key)
            if isinstance(response, list):
                results = response
            elif isinstance(response, dict):
                results = response.get("comments", response.get("results", [response]))
            else:
                results = []
            
            # Map results back to comments (by id or index)
            result_map = {str(r.get("comment_id", r.get("id", ""))): r for r in results}
            
            for c in batch:
                comment_id = c.get("id", "")
                if comment_id in result_map:
                    result = result_map[comment_id]
                    all_results.append({
                        "comment_id": comment_id,
                        "message": c.get("message", ""),
                        "like_count": c.get("like_count", 0),
                        "comment_count": c.get("comment_count", 0),
                        "created_time": c.get("created_time"),
                        "has_attachment": bool(c.get("attachment")),
                        "s_score": float(result.get("s_score") or 0),
                        "intent_weight": float(result.get("intent_weight", 1.0)),
                        "category": result.get("category", "Irrelevant"),
                        "sarcasm": result.get("sarcasm", False),
                        "language": result.get("language", "en")
                    })
                else:
                    # Fallback if result mapping failed
                    all_results.append({
                        "comment_id": comment_id,
                        "message": c.get("message", ""),
                        "like_count": c.get("like_count", 0),
                        "comment_count": c.get("comment_count", 0),
                        "created_time": c.get("created_time"),
                        "has_attachment": bool(c.get("attachment")),
                        "s_score": 0.0,
                        "intent_weight": 1.0,
                        "category": "Irrelevant",
                        "sarcasm": False,
                        "language": "en"
                    })
            
            logger.info(f"✅ Processed batch {i // batch_size + 1}: {len(results)} comments analyzed")
            
        except Exception as e:
            logger.error(f"❌ Error processing batch: {e}")
            # Return defaults for failed batch
            for c in batch:
                all_results.append({
                    "comment_id": c.get("id"),
                    "s_score": 0.0,
                    "intent_weight": 1.0,
                    "category": "Irrelevant",
                    "sarcasm": False,
                    "language": "en",
                    "_error": str(e)
                })
    
    return all_results


async def analyze_comments(
    comments: List[Dict[str, Any]],
    batch_size: int = 50
) -> Dict[str, Any]:
    """
    Main entry point for comment analysis.
    Filters spam, builds parent context, and processes through GPT-4.
    
    Returns:
    {
        "analyzed_comments": [...],
        "total_comments": int,
        "spam_filtered": int,
        "processing_stats": {...}
    }
    """
    if not comments:
        return {
            "analyzed_comments": [],
            "total_comments": 0,
            "spam_filtered": 0,
            "processing_stats": {}
        }
    
    total_comments = len(comments)
    
    # Step 1: Filter spam
    filtered_comments, spam_count = filter_spam_comments(comments)
    
    if not filtered_comments:
        return {
            "analyzed_comments": [],
            "total_comments": total_comments,
            "spam_filtered": spam_count,
            "processing_stats": {"message": "All comments were filtered as spam/noise"}
        }
    
    # Step 2: Build parent context for replies
    parent_context = {}
    for c in filtered_comments:
        comment_id = c.get("id")
        message = c.get("message", "")
        if comment_id and message:
            parent_context[comment_id] = message
    
    # Step 3: Process through GPT-4
    analyzed = await process_comment_batch(filtered_comments, parent_context, batch_size)
    
    return {
        "analyzed_comments": analyzed,
        "total_comments": total_comments,
        "spam_filtered": spam_count,
        "processing_stats": {
            "batches_processed": (len(filtered_comments) + batch_size - 1) // batch_size,
            "comments_analyzed": len(analyzed)
        }
    }
