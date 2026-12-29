from abc import ABC, abstractmethod
from typing import List, Optional
from datetime import datetime
from pydantic import BaseModel


class NormalizedRedditProfile(BaseModel):
    """Normalized Reddit user profile."""
    platform_user_id: str
    username: str
    name: Optional[str] = None
    bio: Optional[str] = None
    location: Optional[str] = None
    website: Optional[str] = None
    followers: int = 0
    karma: int = 0


class NormalizedRedditPost(BaseModel):
    """Normalized Reddit post/comment for ingestion."""
    platform_post_id: str
    author: NormalizedRedditProfile
    text: str
    posted_at: datetime
    url: Optional[str] = None
    subreddit: str = ""
    title: str = ""
    score: int = 0  # upvotes
    num_comments: int = 0
    is_comment: bool = False
    permalink: str = ""


class RedditScraperProvider(ABC):
    @abstractmethod
    def search_posts(self, query: str, limit: int = 100) -> List[NormalizedRedditPost]:
        """Searches Reddit for posts matching the query."""
        pass
