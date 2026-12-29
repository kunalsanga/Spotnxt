from typing import Optional, List
from sqlmodel import SQLModel, Field, Relationship
from datetime import datetime, timezone

class SocialProfile(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    platform_user_id: str = Field(index=True, unique=True)
    username: str
    name: Optional[str] = None
    bio: Optional[str] = None
    location: Optional[str] = None
    website: Optional[str] = None
    followers: int = 0
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    posts: List["Post"] = Relationship(back_populates="profile")

class Post(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    platform_post_id: str = Field(index=True, unique=True)
    profile_id: Optional[int] = Field(default=None, foreign_key="socialprofile.id")
    source: str = Field(default="x", index=True)  # "x" or "reddit"
    text: str
    posted_at: datetime
    url: Optional[str] = None
    metrics_json: str = "{}" # simple json string for likes, replies, etc.
    
    profile: Optional[SocialProfile] = Relationship(back_populates="posts")
    analysis: Optional["ProspectAnalysis"] = Relationship(back_populates="post")

class ProspectAnalysis(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    post_id: int = Field(foreign_key="post.id", unique=True)
    profile_id: int = Field(foreign_key="socialprofile.id")
    
    pain_category: str
    pain_evidence: str
    intent_level: str
    company_fit: str
    spotnxt_fit: str
    total_score: int = Field(index=True)
    score_breakdown: str = "{}"
    reasoning: str
    disqualification_reason: Optional[str] = None
    analyzed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    
    post: Optional[Post] = Relationship(back_populates="analysis")

class SearchJob(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    keyword: str
    source: str = Field(default="x", index=True)  # "x" or "reddit"
    status: str = "PENDING" # PENDING, RUNNING, FETCHING, ANALYZING, COMPLETED, FAILED
    started_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    completed_at: Optional[datetime] = None
    posts_fetched: int = 0
    error_message: Optional[str] = None
