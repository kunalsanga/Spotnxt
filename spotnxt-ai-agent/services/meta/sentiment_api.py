# services/sentiment_api.py
"""
Meta Graph API integration for fetching ad comments and post data.
Used for sentiment analysis pipeline.
"""

import asyncio
import logging
from typing import Dict, Any, List, Optional
from services.meta.meta_api import MetaAdsService, MetaAPIError

logger = logging.getLogger(__name__)

# Inherit from the base Meta service for consistent HTTP handling
meta_service = MetaAdsService()


class SentimentAPIService:
    """
    Service for fetching comments and related data from Meta Graph API.
    Optimized for batch processing with rate limiting.
    """
    
    def __init__(self, max_concurrent: int = 5):
        self.max_concurrent = max_concurrent
        self._semaphore = None
    
    @property
    def semaphore(self) -> asyncio.Semaphore:
        """Lazy initialization of semaphore to ensure it binds to the correct loop."""
        if self._semaphore is None:
            self._semaphore = asyncio.Semaphore(self.max_concurrent)
        return self._semaphore
    
    async def get_page_access_token(self, user_access_token: str) -> Optional[Dict[str, str]]:
        """
        Fetch Page Access Token from User Access Token.
        Returns: {page_id: page_access_token}
        """
        try:
            response = await meta_service._robust_request(
                "GET",
                "/me/accounts",
                user_access_token,
                params={"fields": "name,id,access_token", "limit": 100}
            )
            
            pages = {}
            for page in response.get("data", []):
                pages[page["id"]] = {
                    "name": page.get("name", "Unknown"),
                    "access_token": page.get("access_token")
                }
            
            logger.info(f"📄 Found {len(pages)} page(s) with access tokens")
            return pages
            
        except MetaAPIError as e:
            logger.error(f"❌ Failed to fetch page tokens: {e.message}")
            return None
        except Exception as e:
            logger.error(f"❌ Unexpected error fetching page tokens: {e}")
            return None
    
    async def get_ads_with_post_ids(
        self, 
        ad_account_id: str, 
        access_token: str,
        ad_ids: Optional[List[str]] = None
    ) -> List[Dict[str, Any]]:
        """
        Get ads with their effective_object_story_id (FB) and effective_instagram_story_id (IG).
        Values are returned as flattened entries to ensure comments are fetched for both platforms.
        
        Returns: [{ad_id, ad_name, post_id, creative_id, platform}, ...]
        """
        try:
            endpoint = f"act_{ad_account_id}/ads"
            # Request both FB and IG explicit IDs
            params = {
                "fields": "id,name,creative{id,effective_object_story_id,effective_instagram_story_id,object_story_spec}",
                "limit": 500,
            }
            
            # Filter to specific ads if provided
            if ad_ids:
                import json
                params["filtering"] = f'[{{"field":"id","operator":"IN","value":{json.dumps(ad_ids)}}}]'
            
            logger.info(f"💬 [SENTIMENT DEBUG] Fetching ads from account: {ad_account_id}")
            
            response = await meta_service._robust_request(
                "GET", endpoint, access_token, params=params
            )
            
            all_ads = response.get("data", [])
            logger.info(f"💬 [SENTIMENT DEBUG] Total ads fetched: {len(all_ads)}")
            
            ads_with_posts = []
            for ad in all_ads:
                creative = ad.get("creative", {})
                
                # 1. FB Post ID
                fb_id = creative.get("effective_object_story_id")
                
                # 2. IG Story ID (The actual media ID for IG placement)
                ig_id = creative.get("effective_instagram_story_id")
                
                logger.info(f"💬 [SENTIMENT DEBUG] Ad '{ad.get('name')}' IDs -> FB: {fb_id}, IG: {ig_id}")
                
                # Add FB Post entry
                if fb_id:
                    ads_with_posts.append({
                        "ad_id": ad["id"],
                        "ad_name": ad.get("name", "Unknown Ad"),
                        "post_id": fb_id,
                        "creative_id": creative.get("id"),
                        "platform": "facebook"
                    })
                
                # Add IG Post entry (only if distinct or explicitly exists)
                if ig_id and ig_id != fb_id:
                    ads_with_posts.append({
                        "ad_id": ad["id"],
                        "ad_name": ad.get("name", "Unknown Ad"),
                        "post_id": ig_id,
                        "creative_id": creative.get("id"),
                        "platform": "instagram"
                    })

            logger.info(f"📊 Found {len(ads_with_posts)} total post references (FB+IG) to analyze")
            return ads_with_posts
            
        except MetaAPIError as e:
            logger.error(f"❌ Failed to fetch ads: {e.message}")
            return []
        except Exception as e:
            logger.error(f"❌ Unexpected error fetching ads: {e}")
            return []
    
    async def get_post_comments(
        self,
        post_id: str,
        access_token: str,
        limit: int = 500,
        include_replies: bool = True
    ) -> List[Dict[str, Any]]:
        """
        Fetch comments for a post (Facebook or Instagram).
        Automatically formats Instagram comments to match Facebook schema.
        """
        try:
            # 1. Try fetching as Facebook Post first (most common)
            return await self._get_facebook_comments(post_id, access_token, limit, include_replies)
        except MetaAPIError as e:
            # 2. If that fails (likely due to field mismatch for IG Media), try Instagram
            # Error 100 usually indicates invalid fields for the object type
            if e.meta_code == 100 or "field" in e.message.lower():
                logger.info(f"🔄 Failed to fetch as FB post, retrying as Instagram Media: {post_id}")
                return await self._get_instagram_comments(post_id, access_token, limit, include_replies)
            raise e

    async def _get_facebook_comments(
        self,
        post_id: str,
        access_token: str,
        limit: int,
        include_replies: bool
    ) -> List[Dict[str, Any]]:
        """Fetch comments using Facebook Graph API fields."""
        async with self.semaphore:
            endpoint = f"{post_id}/comments"
            params = {
                "fields": "id,message,like_count,comment_count,created_time,parent_id,attachment,message_tags,is_hidden,from",
                "limit": min(limit, 500),
                "filter": "stream",
                "order": "reverse_chronological"
            }
            
            logger.info(f"💬 [FB] Fetching comments for: {post_id}")
            
            all_comments = []
            next_url = None
            
            response = await meta_service._robust_request(
                "GET", endpoint, access_token, params=params
            )
            all_comments.extend(response.get("data", []))
            
            # Pagination
            paging = response.get("paging", {})
            next_url = paging.get("next")
            
            while next_url and len(all_comments) < limit:
                import urllib.parse
                parsed = urllib.parse.urlparse(next_url)
                query_params = urllib.parse.parse_qs(parsed.query)
                
                if "after" in query_params:
                    params["after"] = query_params["after"][0]
                    response = await meta_service._robust_request(
                        "GET", endpoint, access_token, params=params
                    )
                    all_comments.extend(response.get("data", []))
                    next_url = response.get("paging", {}).get("next")
                else:
                    break
            
            all_comments = all_comments[:limit]
            
        # Fetch replies (usually threaded comments) in parallel for speed
        # This is OUTSIDE the semaphore block to allow other posts to start fetching
        if include_replies and all_comments:
            async def _attach_replies(comment):
                if comment.get("comment_count", 0) > 0:
                    comment["replies"] = await self._get_facebook_replies(
                        comment["id"], access_token
                    )
                return comment

            all_comments = await asyncio.gather(*[_attach_replies(c) for c in all_comments])
            
        return all_comments[:limit]

    async def _get_instagram_comments(
        self,
        media_id: str,
        access_token: str,
        limit: int,
        include_replies: bool
    ) -> List[Dict[str, Any]]:
        """Fetch comments using Instagram Graph API fields and normalize."""
        async with self.semaphore:
            endpoint = f"{media_id}/comments"
            # IG fields differ: text vs message, timestamp vs created_time, username vs from
            params = {
                "fields": "id,text,timestamp,like_count,username,replies{id,text,timestamp,like_count,username}",
                "limit": min(limit, 50), # IG often has lower limits
            }
            
            logger.info(f"📸 [IG] Fetching comments for Media: {media_id}")
            
            all_comments = []
            response = await meta_service._robust_request(
                "GET", endpoint, access_token, params=params
            )
            data = response.get("data", [])
            
            # Normalize IG data to match FB schema
            for item in data:
                normalized = self._normalize_ig_comment(item)
                
                # Handle replies (IG returns them in the 'replies' field if requested, or separate edge)
                # The 'replies' field in the request above gives a summary or list. 
                # If simplified field request works, we get them flattened or nested.
                if include_replies and "replies" in item:
                    replies_data = item["replies"].get("data", [])
                    normalized["replies"] = [
                        self._normalize_ig_comment(r) for r in replies_data
                    ]
                    normalized["comment_count"] = len(replies_data)
                
                all_comments.append(normalized)
            
            # Note: Pagination logic for IG is similar but omitted for brevity in this fallback.
            # Assuming first batch covers most recent 50 relevant for sentiment.
            
            return all_comments

    def _normalize_ig_comment(self, ig_item: Dict[str, Any]) -> Dict[str, Any]:
        """Convert IG comment format to generic format."""
        return {
            "id": ig_item.get("id"),
            "message": ig_item.get("text", ""), # Map text -> message
            "created_time": ig_item.get("timestamp"), # Map timestamp -> created_time
            "like_count": ig_item.get("like_count", 0),
            "from": {"name": ig_item.get("username", "Instagram User")}, # Map username -> from.name
            "is_hidden": ig_item.get("hidden", False),
            "comment_count": 0 # Default, updated if replies found
        }

    async def _get_facebook_replies(
        self,
        comment_id: str,
        access_token: str,
        limit: int = 50
    ) -> List[Dict[str, Any]]:
        """Fetch replies to a specific FB comment."""
        try:
            endpoint = f"{comment_id}/comments"
            params = {
                "fields": "id,message,like_count,created_time,from",
                "limit": limit
            }
            response = await meta_service._robust_request(
                "GET", endpoint, access_token, params=params
            )
            return response.get("data", [])
        except Exception as e:
            logger.warning(f"⚠️ Failed to fetch FB replies for {comment_id}: {e}")
            return []

    async def get_comments_for_multiple_posts(
        self,
        post_ids: List[str],
        access_token: str,
        comments_per_post: int = 200
    ):
        """
        Fetch comments for multiple posts in parallel with controlled concurrency.
        Returns: (comments_map, has_permission_error)
        """
        tasks = [
            self.get_post_comments(post_id, access_token, comments_per_post)
            for post_id in post_ids
        ]
        
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        comments_map = {}
        permission_error_logged = False
        
        for post_id, result in zip(post_ids, results):
            if isinstance(result, Exception):
                is_perm_error = False
                if hasattr(result, 'meta_code') and getattr(result, 'meta_code') in [10, 190, 200]:
                    is_perm_error = True
                elif "pages_read_engagement" in str(result) or "permission" in str(result).lower():
                    is_perm_error = True
                    
                if is_perm_error:
                    if not permission_error_logged:
                        logger.warning(f"⚠️ App missing 'pages_read_engagement' permission. Suppressing remaining warnings for this batch to prevent spam. First error: {result}")
                        permission_error_logged = True
                else:
                    logger.warning(f"⚠️ Failed to get comments for {post_id}: {result}")
                comments_map[post_id] = []
            else:
                comments_map[post_id] = result
        
        total_comments = sum(len(c) for c in comments_map.values())
        logger.info(f"📊 Total comments fetched: {total_comments} across {len(post_ids)} posts")
        
        return comments_map, permission_error_logged


# Singleton instance for reuse
sentiment_api = SentimentAPIService()
