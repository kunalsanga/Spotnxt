import logging
from typing import List, Union
from sqlmodel import Session, select
from core.database import engine
from scrapers.base import XScraperProvider, NormalizedPost
from scrapers.reddit_base import RedditScraperProvider, NormalizedRedditPost
from models.prospect import SocialProfile, Post

logger = logging.getLogger(__name__)

class IngestionService:
    """
    Handles data ingestion, including fetching from the scraper
    and ensuring posts/profiles are deduplicated against the database.
    """
    def __init__(self, scraper: Union[XScraperProvider, RedditScraperProvider], source: str = "x"):
        self.scraper = scraper
        self.source = source

    def run_ingestion(self, query: str, session: Session, limit: int = 100) -> List[Post]:
        """
        Executes a scraper search, deduplicates results, and stores new posts/profiles.
        Returns a list of newly ingested DB Post objects.
        """
        raw_posts = self.scraper.search_posts(query=query, limit=limit)
        logger.info(f"INGESTION ({self.source}): {len(raw_posts)} raw posts returned from scraper for query: '{query}'")
        
        if not raw_posts:
            logger.warning(f"INGESTION ({self.source}): Scraper returned 0 posts for query: '{query}'. Check scraper response.")
            return []
        
        new_posts_db = []
        skipped_count = 0
        error_count = 0

        for raw_post in raw_posts:
            try:
                # Validate basic data
                if not raw_post.platform_post_id:
                    logger.warning(f"Skipping post with no ID: {raw_post.text[:50]}...")
                    skipped_count += 1
                    continue
                if not raw_post.author or not raw_post.author.platform_user_id or not raw_post.author.username:
                    logger.warning(f"Skipping post {raw_post.platform_post_id}: missing author data")
                    skipped_count += 1
                    continue
                if not raw_post.text or len(raw_post.text.strip()) < 5:
                    logger.warning(f"Skipping post {raw_post.platform_post_id}: text too short")
                    skipped_count += 1
                    continue

                # Build metrics JSON based on source
                metrics_json = self._build_metrics_json(raw_post)

                # 1. Check if post already exists (dedup by post ID)
                existing_post = session.exec(
                    select(Post).where(Post.platform_post_id == raw_post.platform_post_id)
                ).first()
                
                if existing_post:
                    logger.debug(f"Post {raw_post.platform_post_id} already exists, skipping")
                    skipped_count += 1
                    continue

                # 2. Check if profile exists, or create it
                # Key: we look up by platform_user_id (the author's unique ID from X)
                profile = session.exec(
                    select(SocialProfile).where(SocialProfile.platform_user_id == raw_post.author.platform_user_id)
                ).first()

                if not profile:
                    profile = SocialProfile(
                        platform_user_id=raw_post.author.platform_user_id,
                        username=raw_post.author.username,
                        name=raw_post.author.name,
                        bio=raw_post.author.bio,
                        location=raw_post.author.location,
                        website=raw_post.author.website,
                        followers=raw_post.author.followers
                    )
                    session.add(profile)
                    session.commit()
                    session.refresh(profile)
                    logger.info(
                        f"NEW PROFILE: @{raw_post.author.username} "
                        f"(id={raw_post.author.platform_user_id}, "
                        f"followers={raw_post.author.followers})"
                    )

                # 3. Create the new post with correct profile linkage
                new_post = Post(
                    platform_post_id=raw_post.platform_post_id,
                    profile_id=profile.id,
                    source=self.source,
                    text=raw_post.text,
                    posted_at=raw_post.posted_at,
                    url=raw_post.url,
                    metrics_json=metrics_json,
                )
                session.add(new_post)
                session.commit()
                session.refresh(new_post)
                
                logger.info(
                    f"INGESTED ({self.source}): Post {raw_post.platform_post_id} "
                    f"by @{raw_post.author.username} "
                    f"(profile_id={profile.id})"
                )
                
                new_posts_db.append(new_post)

            except Exception as e:
                logger.error(f"INGESTION ERROR: Post {getattr(raw_post, 'platform_post_id', '?')}: {type(e).__name__}: {e}")
                error_count += 1
                session.rollback()
                continue

        logger.info(f"INGESTION COMPLETE ({self.source}): {len(new_posts_db)} posts persisted, {skipped_count} skipped, {error_count} errors out of {len(raw_posts)} raw posts")
        return new_posts_db

    def _build_metrics_json(self, raw_post) -> str:
        """Build metrics JSON based on the source platform."""
        import json
        if isinstance(raw_post, NormalizedRedditPost):
            return json.dumps({
                "upvotes": raw_post.score,
                "num_comments": raw_post.num_comments,
                "subreddit": raw_post.subreddit,
                "is_comment": raw_post.is_comment,
            })
        else:
            # X/Twitter post
            return json.dumps({
                "likes": raw_post.likes,
                "replies": raw_post.replies,
                "reposts": raw_post.reposts,
                "views": raw_post.views,
            })
