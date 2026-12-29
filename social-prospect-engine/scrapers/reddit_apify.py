import logging
from typing import List, Optional
from datetime import datetime, timezone
from apify_client import ApifyClient
from tenacity import retry, wait_exponential, stop_after_attempt, retry_if_exception_type

from core.config import settings
from .reddit_base import RedditScraperProvider, NormalizedRedditPost, NormalizedRedditProfile
from .exceptions import ScraperError, ScraperRateLimitError

logger = logging.getLogger(__name__)


class ApifyRedditScraper(RedditScraperProvider):
    """
    Apify implementation of the RedditScraperProvider.
    Uses the harshmaur/reddit-scraper actor which outputs structured JSON
    with dataType discriminator ("post" or "comment").
    
    Input: search queries or Reddit URLs
    Output: posts and comments with author, score, timestamps, etc.
    """
    
    def __init__(self, api_token: str, actor_id: str):
        self.client = ApifyClient(api_token)
        self.actor_id = actor_id

    @retry(
        wait=wait_exponential(multiplier=1, min=2, max=10),
        stop=stop_after_attempt(3),
        retry=retry_if_exception_type(ScraperRateLimitError)
    )
    def search_posts(self, query: str, limit: int = 100) -> List[NormalizedRedditPost]:
        try:
            run_input = {
                "searches": [query],
                "searchPosts": True,
                "searchComments": True,
                "searchCommunities": False,
                "searchUsers": False,
                "sort": "relevance",
                "time": "all",
                "maxItems": limit,
                "includeNSFW": False,
            }
            
            logger.info(f"APIFY REDDIT: Running actor {self.actor_id} with query: '{query}', limit: {limit}")
            run = self.client.actor(self.actor_id).call(run_input=run_input)
            items = self.client.dataset(run.default_dataset_id).list_items().items
            
            logger.info(f"APIFY REDDIT: Returned {len(items)} raw items for query: '{query}'")
            
            if items:
                first_item = items[0]
                logger.info(f"APIFY REDDIT SCHEMA: First item dataType={first_item.get('dataType')}, keys={list(first_item.keys())[:15]}")
            
            normalized_posts = []
            for i, item in enumerate(items):
                try:
                    post = self._map_item(item)
                    if post:
                        normalized_posts.append(post)
                    else:
                        logger.debug(f"Skipping item {i}: filtered out or missing data")
                except Exception as e:
                    logger.warning(f"Skipping item {i}: mapping error: {e}")
            
            logger.info(f"APIFY REDDIT: Successfully normalized {len(normalized_posts)} posts/comments out of {len(items)} raw items")
            return normalized_posts
            
        except ScraperError:
            raise
        except Exception as e:
            if "Rate limit" in str(e) or "429" in str(e):
                raise ScraperRateLimitError(str(e))
            raise ScraperError(f"Apify Reddit scraper failed: {e}")

    def _map_item(self, raw_item: dict) -> Optional[NormalizedRedditPost]:
        """
        Maps a raw Apify Reddit item (post or comment) to NormalizedRedditPost.
        Uses the dataType field to determine the shape.
        """
        data_type = raw_item.get("dataType", "")
        
        if data_type == "post":
            return self._map_post(raw_item)
        elif data_type == "comment":
            return self._map_comment(raw_item)
        else:
            # Unknown type — skip
            logger.debug(f"Unknown dataType '{data_type}', skipping item")
            return None

    def _map_post(self, raw: dict) -> Optional[NormalizedRedditPost]:
        """Maps an Apify Reddit post item to NormalizedRedditPost."""
        # Post ID
        post_id = raw.get("parsedId") or raw.get("id", "")
        if not post_id:
            logger.warning("Reddit post missing ID, skipping")
            return None
        
        # Title + body
        title = raw.get("title", "")
        body = raw.get("body", "")
        
        # Combine title and body for the text field
        text = f"{title}\n\n{body}".strip() if body else title
        if not text or len(text.strip()) < 5:
            logger.debug(f"Reddit post {post_id} has empty text, skipping")
            return None
        
        # Author
        author_name = raw.get("authorName", "")
        author_id = raw.get("parsedAuthorId") or raw.get("authorId", "")
        if not author_name:
            logger.debug(f"Reddit post {post_id} missing author, skipping")
            return None
        
        # Build author profile
        author = NormalizedRedditProfile(
            platform_user_id=author_id or f"reddit_{author_name}",
            username=author_name,
            name=author_name,
            bio=None,
            location=None,
            website=None,
            followers=raw.get("subredditSubscribers", 0),
            karma=0,
        )
        
        # Parse timestamp
        created_at_str = raw.get("createdAt", "")
        try:
            if created_at_str:
                posted_at = datetime.fromisoformat(
                    created_at_str.replace("Z", "+00:00")
                )
            else:
                posted_at = datetime.now(timezone.utc)
        except (ValueError, AttributeError):
            posted_at = datetime.now(timezone.utc)
        
        # URL
        url = raw.get("postUrl", "")
        if not url:
            community = raw.get("parsedCommunityName", "")
            url = f"https://reddit.com/r/{community}/comments/{post_id}"
        
        return NormalizedRedditPost(
            platform_post_id=str(post_id),
            author=author,
            text=text.strip(),
            posted_at=posted_at,
            url=url,
            subreddit=raw.get("parsedCommunityName", raw.get("communityName", "")),
            title=title,
            score=raw.get("score", 0) or 0,
            num_comments=raw.get("commentsCount", 0) or 0,
            is_comment=False,
            permalink=raw.get("postUrl", ""),
        )

    def _map_comment(self, raw: dict) -> Optional[NormalizedRedditPost]:
        """Maps an Apify Reddit comment item to NormalizedRedditPost."""
        comment_id = raw.get("parsedId") or raw.get("id", "")
        if not comment_id:
            return None
        
        body = raw.get("body", "")
        if not body or len(body.strip()) < 5:
            return None
        
        author_name = raw.get("authorName", "")
        author_id = raw.get("parsedAuthorId") or raw.get("authorId", "")
        if not author_name:
            return None
        
        author = NormalizedRedditProfile(
            platform_user_id=author_id or f"reddit_{author_name}",
            username=author_name,
            name=author_name,
            bio=None,
            location=None,
            website=None,
            followers=0,
            karma=0,
        )
        
        created_at_str = raw.get("createdAt", "")
        try:
            if created_at_str:
                posted_at = datetime.fromisoformat(
                    created_at_str.replace("Z", "+00:00")
                )
            else:
                posted_at = datetime.now(timezone.utc)
        except (ValueError, AttributeError):
            posted_at = datetime.now(timezone.utc)
        
        # For comments, use the parent post URL if available
        post_title = raw.get("postTitle", "")
        post_url = raw.get("postUrl", "")
        
        # Build text with context
        text = f"{post_title}\n\nComment: {body}".strip() if post_title else body
        
        url = post_url or f"https://reddit.com/comments/{comment_id}"
        
        return NormalizedRedditPost(
            platform_post_id=str(comment_id),
            author=author,
            text=text.strip(),
            posted_at=posted_at,
            url=url,
            subreddit=raw.get("parsedCommunityName", raw.get("communityName", "")),
            title=post_title,
            score=raw.get("score", 0) or 0,
            num_comments=0,
            is_comment=True,
            permalink=raw.get("commentUrl", url),
        )
