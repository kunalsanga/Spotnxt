from datetime import datetime, timezone
import instructor
from openai import AzureOpenAI
from core.config import settings
from models.prospect import Post
from .prefilter import is_noise
from .schemas import AIAnalysisResult
from .scorer import calculate_score
from .prompts import SYSTEM_PROMPT

class AIPipeline:
    """
    Orchestrates the deterministic pre-filter, structured LLM extraction, 
    and deterministic scoring.
    """
    def __init__(self):
        # Initialize instructor with Azure OpenAI client
        self.client = instructor.from_openai(AzureOpenAI(
            azure_endpoint=settings.azure_openai_endpoint_fast,
            api_key=settings.azure_openai_key_fast,
            api_version=settings.azure_api_version
        ))

    def analyze_post(self, post: Post) -> dict:
        # 1. Deterministic Pre-filter
        if is_noise(post):
            return {
                "status": "rejected_by_prefilter",
                "ai_result": None,
                "score": 0,
                "breakdown": {}
            }

        # 2. AI Structured Extraction
        source = getattr(post, 'source', 'x') or 'x'
        source_label = 'Reddit' if source == 'reddit' else 'X/Twitter'
        
        # Build source-specific context
        source_context = f"Platform: {source_label}\n"
        if source == 'reddit':
            try:
                import json
                metrics = json.loads(post.metrics_json) if post.metrics_json else {}
                subreddit = metrics.get('subreddit', '')
                if subreddit:
                    source_context += f"Subreddit: r/{subreddit}\n"
                source_context += f"Upvotes: {metrics.get('upvotes', 0)}\n"
                source_context += f"Comments: {metrics.get('num_comments', 0)}\n"
            except (json.JSONDecodeError, TypeError):
                pass
        
        prompt_text = f"""
        {source_context}
        AUTHOR:
        Username: {post.profile.username}
        Name: {post.profile.name}
        Bio: {post.profile.bio}
        Followers: {post.profile.followers}
        Location: {post.profile.location}
        
        POST:
        Text: {post.text}
        """

        try:
            ai_result = self.client.chat.completions.create(
                model=settings.azure_fast_model_deployment,
                response_model=AIAnalysisResult,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": prompt_text},
                ]
            )
        except Exception as e:
            # Handle LLM errors gracefully
            print(f"LLM Error: {e}")
            return {"status": "error", "ai_result": None, "score": 0, "breakdown": {}}

        # 3. Deterministic Scorer
        now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
        post_time_naive = post.posted_at.replace(tzinfo=None) if post.posted_at else now_naive
        hours_since_post = int((now_naive - post_time_naive).total_seconds() / 3600)
        score_data = calculate_score(ai_result, hours_since_post)

        return {
            "status": "success",
            "ai_result": ai_result,
            "score": score_data["total"],
            "breakdown": score_data["breakdown"]
        }
