import os
import json
import logging
from datetime import datetime, timezone
from sqlmodel import Session, select, SQLModel

from core.database import engine
from models.prospect import SearchJob, Post, SocialProfile, ProspectAnalysis
from core.workflow import WorkflowOrchestrator
from scrapers.exceptions import ScraperError
from scrapers.reddit_base import NormalizedRedditPost, NormalizedRedditProfile

def print_log(msg):
    with open("validate.log", "a") as f:
        f.write(msg + "\n")
    print(msg)


# --- Mock Reddit Scraper ---
class MockRedditScraper:
    def __init__(self, should_fail=False):
        self.should_fail = should_fail

    def search_posts(self, query: str, limit: int = 100):
        if self.should_fail:
            raise ScraperError("Simulated Reddit Scraper Error")

        return [
            NormalizedRedditPost(
                platform_post_id="reddit_post_abc123",
                author=NormalizedRedditProfile(
                    platform_user_id="reddit_redditor1",
                    username="redditor1",
                    name="Reddit User",
                    bio=None,
                    location=None,
                    website=None,
                    followers=0,
                    karma=5000,
                ),
                text=f"My Meta ads ROAS dropped from 3x to 0.8x in the last month. Anyone else experiencing this in r/ecommerce?",
                posted_at=datetime.now(timezone.utc),
                url="https://reddit.com/r/ecommerce/comments/abc123/my_meta_ads_roas",
                subreddit="ecommerce",
                title="Meta ads ROAS dropped dramatically",
                score=45,
                num_comments=12,
                is_comment=False,
                permalink="https://reddit.com/r/ecommerce/comments/abc123",
            ),
            NormalizedRedditPost(
                platform_post_id="reddit_comment_xyz789",
                author=NormalizedRedditProfile(
                    platform_user_id="reddit_redditor2",
                    username="redditor2",
                    name="Commenter",
                    bio=None,
                    location=None,
                    website=None,
                    followers=0,
                    karma=1200,
                ),
                text="Meta ads ROAS dropped dramatically\n\nComment: I've been having the same issue. My CPA went from $15 to $45 in two weeks. Tried everything - new creatives, different audiences, nothing works.",
                posted_at=datetime.now(timezone.utc),
                url="https://reddit.com/comments/xyz789",
                subreddit="ecommerce",
                title="Meta ads ROAS dropped dramatically",
                score=18,
                num_comments=0,
                is_comment=True,
                permalink="https://reddit.com/comments/xyz789",
            ),
        ]


class MockAIPipeline:
    def __init__(self, should_fail=False):
        self.should_fail = should_fail

    def analyze_post(self, post):
        if self.should_fail:
            return {"status": "error", "error": "Simulated AI Error"}

        class MockAIResult:
            pain_category = "ROAS Decline"
            pain_evidence = "ROAS dropped from 3x to 0.8x"
            intent_level = "HIGH"
            company_fit = "MEDIUM"
            spotnxt_fit = "HIGH"
            reasoning = "Active advertiser experiencing significant ROAS decline"
            disqualification_reason = None

        return {
            "status": "success",
            "ai_result": MockAIResult(),
            "score": 88,
            "breakdown": {"pain": 25, "intent": 20, "icp": 25, "fit": 15, "recency": 5, "company": 5},
            "disqualification_reason": None,
        }


def setup_db():
    SQLModel.metadata.drop_all(engine)
    SQLModel.metadata.create_all(engine)


def test_reddit_successful_flow():
    """Test that a Reddit job processes correctly end-to-end."""
    print_log("=== Testing Reddit Successful Flow ===")
    setup_db()
    with Session(engine) as session:
        job = SearchJob(keyword="Meta ads ROAS", source="reddit", status="PENDING")
        session.add(job)
        session.commit()
        job_id = job.id

    orchestrator = WorkflowOrchestrator(
        scraper=MockRedditScraper(), ai_pipeline=MockAIPipeline(), source="reddit"
    )
    orchestrator.process_job(job_id)

    with Session(engine) as session:
        job = session.get(SearchJob, job_id)
        assert job.status == "COMPLETED", f"Expected COMPLETED, got {job.status}"
        assert job.posts_fetched == 2, f"Expected 2 posts fetched, got {job.posts_fetched}"

        posts = session.exec(select(Post)).all()
        assert len(posts) == 2, f"Expected 2 posts, got {len(posts)}"

        # Verify source field
        for post in posts:
            assert post.source == "reddit", f"Expected source='reddit', got {post.source}"

        # Verify first post details
        post1 = posts[0]
        assert post1.platform_post_id == "reddit_post_abc123"
        assert post1.url == "https://reddit.com/r/ecommerce/comments/abc123/my_meta_ads_roas"

        # Verify metrics JSON contains Reddit-specific fields
        metrics = json.loads(post1.metrics_json)
        assert metrics.get("subreddit") == "ecommerce"
        assert metrics.get("upvotes") == 45
        assert metrics.get("num_comments") == 12
        assert metrics.get("is_comment") is False

        # Verify analysis exists
        analyses = session.exec(select(ProspectAnalysis)).all()
        assert len(analyses) == 2
        assert analyses[0].total_score == 88

    print_log("Reddit Successful Flow Validated.")


def test_reddit_source_routing():
    """Test that jobs are routed to the correct scraper based on source."""
    print_log("=== Testing Reddit Source Routing ===")
    setup_db()

    # Create X job
    with Session(engine) as session:
        x_job = SearchJob(keyword="test x", source="x", status="PENDING")
        session.add(x_job)
        session.commit()
        x_job_id = x_job.id

    # Create Reddit job
    with Session(engine) as session:
        reddit_job = SearchJob(keyword="test reddit", source="reddit", status="PENDING")
        session.add(reddit_job)
        session.commit()
        reddit_job_id = reddit_job.id

    # Process X job
    from scrapers.base import NormalizedPost, NormalizedProfile
    class MockXScraper:
        def search_posts(self, query, limit=100):
            return [
                NormalizedPost(
                    platform_post_id="x_post_1",
                    author=NormalizedProfile(
                        platform_user_id="x_user_1",
                        username="xuser",
                        name="X User",
                        followers=500,
                    ),
                    text="Testing X post for ROAS",
                    posted_at=datetime.now(timezone.utc),
                    url="https://x.com/xuser/status/1",
                    likes=10, replies=2, reposts=1, views=50,
                )
            ]

    x_orchestrator = WorkflowOrchestrator(scraper=MockXScraper(), ai_pipeline=MockAIPipeline(), source="x")
    x_orchestrator.process_job(x_job_id)

    # Process Reddit job
    reddit_orchestrator = WorkflowOrchestrator(
        scraper=MockRedditScraper(), ai_pipeline=MockAIPipeline(), source="reddit"
    )
    reddit_orchestrator.process_job(reddit_job_id)

    with Session(engine) as session:
        x_posts = session.exec(select(Post).where(Post.source == "x")).all()
        reddit_posts = session.exec(select(Post).where(Post.source == "reddit")).all()

        assert len(x_posts) == 1, f"Expected 1 X post, got {len(x_posts)}"
        assert len(reddit_posts) == 2, f"Expected 2 Reddit posts, got {len(reddit_posts)}"

        assert x_posts[0].source == "x"
        assert reddit_posts[0].source == "reddit"
        assert reddit_posts[1].source == "reddit"

    print_log("Reddit Source Routing Validated.")


def test_reddit_scraper_failure():
    """Test that a Reddit scraper failure is handled gracefully."""
    print_log("=== Testing Reddit Scraper Failure ===")
    setup_db()
    with Session(engine) as session:
        job = SearchJob(keyword="fail reddit", source="reddit", status="PENDING")
        session.add(job)
        session.commit()
        job_id = job.id

    orchestrator = WorkflowOrchestrator(
        scraper=MockRedditScraper(should_fail=True), ai_pipeline=MockAIPipeline(), source="reddit"
    )
    orchestrator.process_job(job_id)

    with Session(engine) as session:
        job = session.get(SearchJob, job_id)
        assert job.status == "FAILED"
        assert "Simulated Reddit Scraper Error" in job.error_message

    print_log("Reddit Scraper Failure Validated.")


def test_reddit_post_normalization():
    """Test that Reddit posts are normalized correctly."""
    print_log("=== Testing Reddit Post Normalization ===")

    # Test post mapping
    profile = NormalizedRedditProfile(
        platform_user_id="u_testuser",
        username="testuser",
        name="Test User",
        karma=1000,
    )
    post = NormalizedRedditPost(
        platform_post_id="abc123",
        author=profile,
        text="Test post about Meta ads",
        posted_at=datetime.now(timezone.utc),
        url="https://reddit.com/r/test/comments/abc123",
        subreddit="test",
        title="Test post",
        score=10,
        num_comments=5,
        is_comment=False,
        permalink="https://reddit.com/r/test/comments/abc123",
    )

    assert post.platform_post_id == "abc123"
    assert post.author.username == "testuser"
    assert post.subreddit == "test"
    assert post.score == 10
    assert post.is_comment is False

    # Test comment mapping
    comment = NormalizedRedditPost(
        platform_post_id="xyz789",
        author=profile,
        text="Test comment",
        posted_at=datetime.now(timezone.utc),
        url="https://reddit.com/comments/xyz789",
        subreddit="test",
        title="Parent post",
        score=3,
        num_comments=0,
        is_comment=True,
        permalink="https://reddit.com/comments/xyz789",
    )

    assert comment.is_comment is True
    assert comment.title == "Parent post"

    print_log("Reddit Post Normalization Validated.")


def test_source_field_backward_compatibility():
    """Test that existing X posts without explicit source default to 'x'."""
    print_log("=== Testing Source Field Backward Compatibility ===")
    setup_db()
    with Session(engine) as session:
        # Simulate legacy X post (no source specified)
        profile = SocialProfile(
            platform_user_id="legacy_user",
            username="legacyuser",
            name="Legacy User",
            followers=100,
        )
        session.add(profile)
        session.commit()
        session.refresh(profile)

        post = Post(
            platform_post_id="legacy_post_1",
            profile_id=profile.id,
            text="Legacy X post about Meta ads",
            posted_at=datetime.now(timezone.utc),
            url="https://x.com/legacyuser/status/1",
        )
        session.add(post)
        session.commit()
        session.refresh(post)

        # Verify default source
        assert post.source == "x", f"Expected default source='x', got {post.source}"

    print_log("Source Field Backward Compatibility Validated.")


def test_api_source_filter():
    """Test that the API correctly filters by source."""
    print_log("=== Testing API Source Filter ===")
    setup_db()
    with Session(engine) as session:
        # Create X profile and posts
        x_profile = SocialProfile(platform_user_id="api_x_user", username="xuser", name="X User", followers=100)
        session.add(x_profile)
        session.commit()
        session.refresh(x_profile)

        x_post = Post(platform_post_id="api_x_post", profile_id=x_profile.id, source="x",
                      text="X post about ROAS", posted_at=datetime.now(timezone.utc))
        session.add(x_post)
        session.commit()
        session.refresh(x_post)

        x_analysis = ProspectAnalysis(post=x_post, profile_id=x_profile.id,
                                      pain_category="ROAS Decline", pain_evidence="ROAS dropped",
                                      intent_level="HIGH", company_fit="MEDIUM", spotnxt_fit="HIGH",
                                      total_score=85, reasoning="X prospect", score_breakdown="{}")
        session.add(x_analysis)

        # Create Reddit profile and posts
        reddit_profile = SocialProfile(platform_user_id="api_reddit_user", username="reddituser",
                                       name="Reddit User", followers=0)
        session.add(reddit_profile)
        session.commit()
        session.refresh(reddit_profile)

        reddit_post = Post(platform_post_id="api_reddit_post", profile_id=reddit_profile.id, source="reddit",
                           text="Reddit post about ROAS", posted_at=datetime.now(timezone.utc),
                           metrics_json=json.dumps({"subreddit": "ecommerce", "upvotes": 42, "num_comments": 8, "is_comment": False}))
        session.add(reddit_post)
        session.commit()
        session.refresh(reddit_post)

        reddit_analysis = ProspectAnalysis(post=reddit_post, profile_id=reddit_profile.id,
                                           pain_category="ROAS Decline", pain_evidence="ROAS dropped on Reddit",
                                           intent_level="MEDIUM", company_fit="LOW", spotnxt_fit="MEDIUM",
                                           total_score=65, reasoning="Reddit prospect", score_breakdown="{}")
        session.add(reddit_analysis)
        session.commit()

    # Test API filtering
    from fastapi.testclient import TestClient
    from main import app
    client = TestClient(app)

    # All sources
    response = client.get("/api/prospects?status=analyzed")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 2, f"Expected 2 prospects (all), got {len(data)}"
    sources = [p["source"] for p in data]
    assert "x" in sources
    assert "reddit" in sources

    # X only
    response = client.get("/api/prospects?status=analyzed&source=x")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["source"] == "x"

    # Reddit only
    response = client.get("/api/prospects?status=analyzed&source=reddit")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["source"] == "reddit"
    assert data[0]["post"].get("subreddit") == "ecommerce"

    print_log("API Source Filter Validated.")


def test_csv_source_column():
    """Test that CSV export includes Source column."""
    print_log("=== Testing CSV Source Column ===")
    setup_db()
    with Session(engine) as session:
        profile = SocialProfile(platform_user_id="csv_user", username="csvuser", name="CSV User", followers=50)
        session.add(profile)
        session.commit()
        session.refresh(profile)

        post = Post(platform_post_id="csv_post", profile_id=profile.id, source="reddit",
                    text="CSV test post", posted_at=datetime.now(timezone.utc))
        session.add(post)
        session.commit()
        session.refresh(post)

        analysis = ProspectAnalysis(post=post, profile_id=profile.id,
                                    pain_category="None", pain_evidence="None",
                                    intent_level="LOW", company_fit="LOW", spotnxt_fit="LOW",
                                    total_score=10, reasoning="CSV test", score_breakdown="{}")
        session.add(analysis)
        session.commit()

    from fastapi.testclient import TestClient
    from main import app
    import csv
    from io import StringIO
    client = TestClient(app)

    response = client.get("/api/prospects/csv?status=analyzed")
    assert response.status_code == 200
    content = response.content.decode("utf-8")
    csv_reader = csv.reader(StringIO(content))
    rows = list(csv_reader)

    # Header should have Source as first column
    assert rows[0][0] == "Source", f"Expected first column 'Source', got '{rows[0][0]}'"
    # Data row should have REDDIT
    assert rows[1][0] == "REDDIT", f"Expected 'REDDIT' in source column, got '{rows[1][0]}'"

    print_log("CSV Source Column Validated.")


if __name__ == "__main__":
    try:
        test_reddit_successful_flow()
        test_reddit_source_routing()
        test_reddit_scraper_failure()
        test_reddit_post_normalization()
        test_source_field_backward_compatibility()
        test_api_source_filter()
        test_csv_source_column()
        print_log("ALL REDDIT TESTS PASSED.")
    except Exception as e:
        print_log(f"Reddit test failed: {e}")
        raise
