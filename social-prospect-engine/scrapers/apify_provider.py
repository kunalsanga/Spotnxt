import logging
from typing import List, Optional
from datetime import datetime, timezone
from apify_client import ApifyClient
from tenacity import retry, wait_exponential, stop_after_attempt, retry_if_exception_type

from core.config import settings

from .base import XScraperProvider, NormalizedPost, NormalizedProfile
from .exceptions import ScraperError, ScraperRateLimitError

logger = logging.getLogger(__name__)

class ApifyXScraper(XScraperProvider):
    """
    Apify implementation of the XScraperProvider.
    Assumes an actor output format similar to `apify/twitter-scraper`.
    """
    def __init__(self, api_token: str, actor_id: str):
        self.client = ApifyClient(api_token)
        self.actor_id = actor_id
        
        if settings.x_login_cookies:
            raw = settings.x_login_cookies.strip()
            if "auth_token=" not in raw or "ct0=" not in raw:
                raise ScraperError("X_LOGIN_COOKIES is missing auth_token or ct0.")

    @retry(
        wait=wait_exponential(multiplier=1, min=2, max=10),
        stop=stop_after_attempt(3),
        retry=retry_if_exception_type(ScraperRateLimitError)
    )
    def search_posts(self, query: str, limit: int = 100) -> List[NormalizedPost]:
        try:
            run_input = {
                "dryRun": False,
                "emitPerInputLedger": False,
                "flattenAuthor": False,
                "hydrateFullUser": True,
                "ignoreCrossRunCache": False,
                "includeReplies": False,
                "includeSearchTerms": True,
                "jsonLogs": False,
                "maxResults": limit,
                "onlyImage": False,
                "onlyQuote": False,
                "onlyTwitterBlue": False,
                "onlyVerifiedUsers": False,
                "onlyVideo": False,
                "profiles": [],
                "scrapeMode": "x-search-scraper",
                "searchQueries": [query],
                "tweetURLs": [],
                "loginCookies": settings.x_login_cookies,
                "useCrossRunCache": False
            }
            run = self.client.actor(self.actor_id).call(run_input=run_input)
            items = self.client.dataset(run.default_dataset_id).list_items().items
            
            logger.info(f"Apify returned {len(items)} raw items for query: '{query}'")
            
            # Diagnostic: log the top-level keys of the first item to verify schema
            if items:
                first_item = items[0]
                top_keys = list(first_item.keys())
                logger.info(f"APIFY SCHEMA: First item top-level keys: {top_keys}")
                # Log author/user structure if present
                if "author" in first_item and isinstance(first_item["author"], dict):
                    logger.info(f"APIFY SCHEMA: 'author' keys: {list(first_item['author'].keys())}")
                elif "user" in first_item and isinstance(first_item["user"], dict):
                    logger.info(f"APIFY SCHEMA: 'user' keys: {list(first_item['user'].keys())}")
                else:
                    logger.warning(f"APIFY SCHEMA: No 'author' or 'user' key found in first item. Available keys: {top_keys}")
            
            normalized_posts = []
            for i, item in enumerate(items):
                try:
                    post = self._map_post(item)
                    if post:
                        normalized_posts.append(post)
                    else:
                        logger.warning(f"Skipping item {i}: failed to map (missing critical data)")
                except Exception as e:
                    logger.warning(f"Skipping item {i}: mapping error: {e}")
            
            logger.info(f"Successfully normalized {len(normalized_posts)} posts out of {len(items)} raw items")
            return normalized_posts
            
        except ScraperError:
            raise
        except Exception as e:
            if "Rate limit" in str(e):
                raise ScraperRateLimitError(str(e))
            raise ScraperError(f"Apify scraper failed: {e}")

    def fetch_profile(self, username: str) -> Optional[NormalizedProfile]:
        return None

    @staticmethod
    def _safe_int(value, default: int = 0) -> int:
        """Safely convert a value to int, handling None, strings, floats."""
        if value is None:
            return default
        try:
            return int(value)
        except (ValueError, TypeError):
            return default

    @staticmethod
    def _is_error_object(item: dict) -> bool:
        """
        Detect Apify error/invalid objects that are NOT real tweets.
        Handles: {type: "error"}, {error: "...", message: "..."},
        {statusCode: ..., message: ...}, etc.
        """
        if item.get("type") == "error":
            return True
        if item.get("type") not in (None, "tweet", "Tweet"):
            # Unknown type that isn't a tweet
            if "error" in item or "message" in item:
                return True
        if item.get("error") or item.get("message"):
            # Object with no 'type' but has error/message fields — likely an error
            if not item.get("tweetId") and not item.get("id"):
                return True
        if item.get("statusCode") and not item.get("tweetId"):
            return True
        return False

    def _map_post(self, raw_item: dict) -> Optional[NormalizedPost]:
        """
        Maps a raw Apify JSON item to the NormalizedPost contract.
        Returns None if critical data is missing.
        """
        # Handle Apify error objects
        if self._is_error_object(raw_item):
            err_msg = raw_item.get("error", raw_item.get("message", raw_item.get("statusCode", "unknown")))
            logger.warning(f"APIFY ERROR OBJECT: {err_msg} | keys={list(raw_item.keys())}")
            return None

        # Extract post ID - prefer tweetId (Apify actor's primary field)
        raw_id = raw_item.get("tweetId", raw_item.get("id"))
        if raw_id is None or raw_id == "" or raw_id == 0 or raw_id == "0":
            logger.warning(f"Post missing tweetId/id (raw: {raw_id}), skipping. Keys: {list(raw_item.keys())}")
            return None
        post_id = str(raw_id)

        # Extract text - prefer fullText (Apify's primary field), fall back to text
        text = raw_item.get("fullText", raw_item.get("text", raw_item.get("full_text", "")))
        if not text or len(str(text).strip()) < 5:
            logger.warning(f"Post {post_id} has empty/short text, skipping")
            return None

        # --- AUTHOR EXTRACTION (most critical part) ---
        # The Apify actor can return author data in different structures.
        # We try multiple paths to find the correct per-post author.
        user_data = None

        # Path 1: "author" key (most common for hydrated tweets)
        raw_author = raw_item.get("author")
        if isinstance(raw_author, dict) and raw_author:
            user_data = raw_author

        # Path 2: "user" key (alternative format)
        if not user_data:
            raw_user = raw_item.get("user")
            if isinstance(raw_user, dict) and raw_user:
                user_data = raw_user

        # Path 3: "core" -> "user" (some actors nest it)
        if not user_data:
            core_user = raw_item.get("core", {})
            if isinstance(core_user, dict):
                raw_core_user = core_user.get("user")
                if isinstance(raw_core_user, dict) and raw_core_user:
                    user_data = raw_core_user

        # Path 4: Fallback - extract username from tweet URL
        if not user_data:
            tweet_url = raw_item.get("url", "")
            if tweet_url and "/status/" in tweet_url:
                parts = tweet_url.split("/status/")
                if parts[0]:
                    url_username = parts[0].rstrip("/").split("/")[-1]
                    if url_username and url_username not in ("", "x", "twitter"):
                        logger.info(f"Post {post_id}: no author dict, extracting username '{url_username}' from URL")
                        user_data = {
                            "userName": url_username,
                            "name": url_username,
                            "description": "",
                            "followers": 0,
                        }

        if not user_data:
            logger.warning(f"Post {post_id} has no author data and no URL fallback, skipping")
            return None

        # --- Build profile from extracted user data ---
        # Prefer twitterId, then 'id', then fall back to username-based identifier.
        # Handle None, 0, empty string, and whitespace-only strings.
        raw_twitter_id = user_data.get("twitterId")
        raw_user_id = user_data.get("id")
        raw_username = (
            user_data.get("userName")
            or user_data.get("screen_name")
            or user_data.get("username")
            or ""
        )
        username = str(raw_username).strip().lstrip("@")

        # Determine platform_user_id
        user_id = ""
        if raw_twitter_id not in (None, 0, "", "0"):
            user_id = str(raw_twitter_id).strip()
        elif raw_user_id not in (None, 0, "", "0"):
            user_id = str(raw_user_id).strip()

        if not user_id and username:
            user_id = f"username_{username}"
            logger.info(f"Post {post_id}: no numeric ID, using username as identifier: {username}")

        if not username:
            logger.warning(f"Post {post_id} author missing username (raw: {raw_username}), skipping")
            return None

        if not user_id:
            logger.warning(f"Post {post_id} author has no usable identifier, skipping")
            return None

        profile = NormalizedProfile(
            platform_user_id=user_id,
            username=username,
            name=user_data.get("name"),
            bio=user_data.get("description") or user_data.get("bio"),
            location=user_data.get("location"),
            website=user_data.get("url") or user_data.get("websiteUrl"),
            followers=self._safe_int(user_data.get("followers", user_data.get("followers_count"))),
            following_count=self._safe_int(user_data.get("following", user_data.get("friends_count"))),
            is_verified=bool(user_data.get("isBlueVerified", user_data.get("verified", False))),
        )

        # Parse date safely
        created_at_str = (
            raw_item.get("normalizedCreatedAt")
            or raw_item.get("createdAt")
            or raw_item.get("created_at")
        )
        try:
            if created_at_str:
                posted_at = datetime.fromisoformat(
                    str(created_at_str).replace("Z", "+00:00")
                )
            else:
                posted_at = datetime.now(timezone.utc)
        except (ValueError, AttributeError):
            posted_at = datetime.now(timezone.utc)

        # Extract URL
        url = raw_item.get("url", "")
        if not url and post_id:
            url = f"https://x.com/{username}/status/{post_id}"

        return NormalizedPost(
            platform_post_id=post_id,
            author=profile,
            text=text.strip(),
            posted_at=posted_at,
            url=url,
            likes=self._safe_int(
                raw_item.get("likeCount", raw_item.get("likes", raw_item.get("favorite_count")))
            ),
            replies=self._safe_int(
                raw_item.get("replyCount", raw_item.get("replies", raw_item.get("reply_count")))
            ),
            reposts=self._safe_int(
                raw_item.get("retweetCount", raw_item.get("retweets", raw_item.get("retweet_count")))
            ),
            views=self._safe_int(raw_item.get("viewCount", raw_item.get("views"))),
        )
