from abc import ABC, abstractmethod
from typing import List, Optional
from datetime import datetime
from pydantic import BaseModel

class NormalizedProfile(BaseModel):
    platform_user_id: str
    username: str
    name: Optional[str] = None
    bio: Optional[str] = None
    location: Optional[str] = None
    website: Optional[str] = None
    followers: int = 0
    following_count: int = 0
    is_verified: bool = False

class NormalizedPost(BaseModel):
    platform_post_id: str
    author: NormalizedProfile
    text: str
    posted_at: datetime
    url: Optional[str] = None
    likes: int = 0
    replies: int = 0
    reposts: int = 0
    views: int = 0

class XScraperProvider(ABC):
    @abstractmethod
    def search_posts(self, query: str, limit: int = 100) -> List[NormalizedPost]:
        """Searches X for posts matching the query."""
        pass

    @abstractmethod
    def fetch_profile(self, username: str) -> Optional[NormalizedProfile]:
        """Fetches detailed profile information for a user."""
        pass
