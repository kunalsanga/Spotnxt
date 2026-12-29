"""
Comprehensive test suite for Social Prospect Engine.
Tests scoring logic, author mapping, validation, lifecycle, API, and CSV quality.
"""
import json
import csv
from io import StringIO
from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock, patch

import pytest
from sqlmodel import Session, select, SQLModel
from fastapi.testclient import TestClient

from core.database import engine
from models.prospect import SearchJob, Post, SocialProfile, ProspectAnalysis
from core.workflow import WorkflowOrchestrator
from scrapers.base import NormalizedPost, NormalizedProfile
from scrapers.exceptions import ScraperError
from ai.schemas import AIAnalysisResult
from ai.scorer import calculate_score
from ai.prefilter import is_noise, validate_post
from main import app


def setup_db():
    SQLModel.metadata.drop_all(engine)
    SQLModel.metadata.create_all(engine)


# ============================================================
# 1. SCORING LOGIC TESTS
# ============================================================

class TestScoringLogic:
    """Tests for the scoring pipeline."""

    def test_relevant_post_not_disqualified(self):
        """A relevant Meta Ads post with Medium intent should NOT be score 0."""
        result = AIAnalysisResult(
            is_relevant=True,
            is_icp=False,  # Not a perfect ICP match
            company_fit="LOW",
            pain_category="Creative Fatigue",
            pain_evidence="Creative fatigue is killing our ROAS",
            intent_level="MEDIUM",
            spotnxt_fit="HIGH",
            reasoning="Relevant creative fatigue discussion"
        )
        score_data = calculate_score(result, hours_since_post=12)
        assert score_data["total"] > 0, "Relevant post with Spotnxt fit HIGH should NOT be score 0"
        assert score_data["disqualification_reason"] is None

    def test_irrelevant_post_disqualified(self):
        """A completely irrelevant post (football) should get score 0."""
        result = AIAnalysisResult(
            is_relevant=False,
            is_icp=False,
            company_fit="LOW",
            pain_category="None",
            pain_evidence="None",
            intent_level="LOW",
            spotnxt_fit="LOW",
            reasoning="Irrelevant"
        )
        score_data = calculate_score(result, hours_since_post=24)
        assert score_data["total"] == 0
        assert score_data["disqualification_reason"] is not None

    def test_high_intent_roas_high_score(self):
        """High-intent ROAS problem should score ~100."""
        result = AIAnalysisResult(
            is_relevant=True,
            is_icp=True,
            company_fit="HIGH",
            pain_category="ROAS Decline",
            pain_evidence="ROAS dropped from 4.2x to 1.8x",
            intent_level="HIGH",
            spotnxt_fit="HIGH",
            reasoning="High intent ecom founder with ROAS decline"
        )
        score_data = calculate_score(result, hours_since_post=6)
        assert score_data["total"] >= 85, f"High-intent ROAS should score >= 85, got {score_data['total']}"

    def test_creative_fatigue_meaningful_score(self):
        """Creative fatigue post should get meaningful score, not 0."""
        result = AIAnalysisResult(
            is_relevant=True,
            is_icp=False,  # Not perfectly ICP-qualified
            company_fit="LOW",
            pain_category="Creative Fatigue",
            pain_evidence="Creative fatigue is killing our ROAS",
            intent_level="MEDIUM",
            spotnxt_fit="HIGH",
            reasoning="Creative fatigue discussion"
        )
        score_data = calculate_score(result, hours_since_post=24)
        assert score_data["total"] >= 30, f"Creative fatigue should score >= 30, got {score_data['total']}"
        assert "icp" in score_data["breakdown"]
        assert score_data["breakdown"]["icp"] == 5  # Reduced ICP but not zero

    def test_icp_match_gives_full_credit(self):
        """ICP match gives full 25 points."""
        result_with_icp = AIAnalysisResult(
            is_relevant=True, is_icp=True, company_fit="MEDIUM",
            pain_category="CPA Increase", pain_evidence="CPA rising",
            intent_level="MEDIUM", spotnxt_fit="MEDIUM", reasoning="test"
        )
        result_without_icp = AIAnalysisResult(
            is_relevant=True, is_icp=False, company_fit="MEDIUM",
            pain_category="CPA Increase", pain_evidence="CPA rising",
            intent_level="MEDIUM", spotnxt_fit="MEDIUM", reasoning="test"
        )
        score_with = calculate_score(result_with_icp, 24)["total"]
        score_without = calculate_score(result_without_icp, 24)["total"]
        assert score_with > score_without, "ICP match should yield higher score"
        assert score_with - score_without == 20, "ICP match difference should be exactly 20 (25-5)"

    def test_recency_scoring(self):
        """Recent posts should score higher than old posts."""
        result = AIAnalysisResult(
            is_relevant=True, is_icp=True, company_fit="MEDIUM",
            pain_category="ROAS Decline", pain_evidence="test",
            intent_level="HIGH", spotnxt_fit="HIGH", reasoning="test"
        )
        score_recent = calculate_score(result, 12)["total"]
        score_old = calculate_score(result, 100)["total"]
        assert score_recent > score_old, "Recent posts should score higher"

    def test_score_breakdown_structure(self):
        """Score breakdown should contain all expected keys."""
        result = AIAnalysisResult(
            is_relevant=True, is_icp=True, company_fit="HIGH",
            pain_category="ROAS Decline", pain_evidence="test",
            intent_level="HIGH", spotnxt_fit="HIGH", reasoning="test"
        )
        score_data = calculate_score(result, 12)
        breakdown = score_data["breakdown"]
        assert "icp" in breakdown
        assert "pain" in breakdown
        assert "intent" in breakdown
        assert "fit" in breakdown
        assert "recency" in breakdown
        assert "company" in breakdown


# ============================================================
# 2. PREFILTER TESTS
# ============================================================

class TestPrefilter:
    """Tests for the deterministic pre-filter."""

    def test_agency_rejected(self):
        """Agency selling services should be rejected."""
        post = Post(
            platform_post_id="test",
            text="We help ecom brands fix their Meta ROAS decline. DM me.",
            posted_at=datetime.now(timezone.utc),
            profile=SocialProfile(
                platform_user_id="u1", username="agency_dan",
                name="Dan", bio="Marketing Agency Founder"
            )
        )
        assert is_noise(post) is True

    def test_relevant_post_not_rejected(self):
        """Relevant Meta Ads discussion should NOT be rejected."""
        post = Post(
            platform_post_id="test",
            text="Meta ads creative fatigue is killing our ROAS",
            posted_at=datetime.now(timezone.utc),
            profile=SocialProfile(
                platform_user_id="u2", username="ecom_brand",
                name="Brand Owner", bio="E-commerce founder"
            )
        )
        assert is_noise(post) is False

    def test_crypto_rejected(self):
        """Crypto posts should be rejected."""
        post = Post(
            platform_post_id="test",
            text="Buy my NFT collection now!",
            posted_at=datetime.now(timezone.utc),
            profile=SocialProfile(
                platform_user_id="u3", username="crypto_guy",
                name="Crypto", bio="Web3 enthusiast"
            )
        )
        assert is_noise(post) is True

    def test_empty_text_rejected_by_validation(self):
        """Empty text should fail validation."""
        post = Post(
            platform_post_id="test",
            text="",
            posted_at=datetime.now(timezone.utc),
            profile=SocialProfile(
                platform_user_id="u1", username="user1", name="User"
            )
        )
        is_valid, reason = validate_post(post)
        assert is_valid is False
        assert "short" in reason.lower() or "empty" in reason.lower()

    def test_missing_profile_rejected_by_validation(self):
        """Post with no profile should fail validation."""
        post = Post(
            platform_post_id="test",
            text="Some text about Meta ads",
            posted_at=datetime.now(timezone.utc),
            profile=None
        )
        is_valid, reason = validate_post(post)
        assert is_valid is False

    def test_valid_post_passes_validation(self):
        """Valid post with profile should pass validation."""
        post = Post(
            platform_post_id="test",
            text="Meta ads ROAS is declining",
            posted_at=datetime.now(timezone.utc),
            profile=SocialProfile(
                platform_user_id="u1", username="user1", name="User"
            )
        )
        is_valid, reason = validate_post(post)
        assert is_valid is True
        assert reason is None


# ============================================================
# 3. AUTHOR/PROFILE MAPPING TESTS
# ============================================================

class TestAuthorProfileMapping:
    """Tests for correct author/profile association."""

    def setup_method(self):
        setup_db()

    def test_correct_profile_per_post(self):
        """Each post should be associated with the correct author profile."""
        with Session(engine) as session:
            # Create distinct profiles
            p1 = SocialProfile(platform_user_id="uid1", username="alice", name="Alice", followers=1000)
            p2 = SocialProfile(platform_user_id="uid2", username="bob", name="Bob", followers=2000)
            session.add_all([p1, p2])
            session.commit()
            session.refresh(p1)
            session.refresh(p2)

            # Create posts with different profiles
            post1 = Post(
                platform_post_id="tweet1", profile_id=p1.id,
                text="Meta ads are expensive", posted_at=datetime.now(timezone.utc)
            )
            post2 = Post(
                platform_post_id="tweet2", profile_id=p2.id,
                text="ROAS is dropping fast", posted_at=datetime.now(timezone.utc)
            )
            session.add_all([post1, post2])
            session.commit()

            # Verify correct mapping
            fetched_post1 = session.exec(select(Post).where(Post.platform_post_id == "tweet1")).first()
            fetched_post2 = session.exec(select(Post).where(Post.platform_post_id == "tweet2")).first()

            assert fetched_post1.profile.username == "alice"
            assert fetched_post2.profile.username == "bob"
            assert fetched_post1.profile.platform_user_id == "uid1"
            assert fetched_post2.profile.platform_user_id == "uid2"

    def test_different_authors_different_profiles(self):
        """Two posts by different authors should have different profiles."""
        with Session(engine) as session:
            profile_a = SocialProfile(platform_user_id="uid_a", username="author_a", name="Author A")
            profile_b = SocialProfile(platform_user_id="uid_b", username="author_b", name="Author B")
            session.add_all([profile_a, profile_b])
            session.commit()
            session.refresh(profile_a)
            session.refresh(profile_b)

            post_a = Post(
                platform_post_id="post_a", profile_id=profile_a.id,
                text="Post by A", posted_at=datetime.now(timezone.utc)
            )
            post_b = Post(
                platform_post_id="post_b", profile_id=profile_b.id,
                text="Post by B", posted_at=datetime.now(timezone.utc)
            )
            session.add_all([post_a, post_b])
            session.commit()

            assert post_a.profile_id != post_b.profile_id
            assert post_a.profile.username == "author_a"
            assert post_b.profile.username == "author_b"

    def test_ingestion_creates_correct_profiles(self):
        """Ingestion should create separate profiles for different authors."""
        class MockScraper:
            def search_posts(self, query, limit=100):
                return [
                    NormalizedPost(
                        platform_post_id="ingest_post_1",
                        author=NormalizedProfile(
                            platform_user_id="ingest_uid_1",
                            username="alice_abc", name="Alice", bio="Ecom", followers=500
                        ),
                        text="Meta ads are costing too much",
                        posted_at=datetime.now(timezone.utc)
                    ),
                    NormalizedPost(
                        platform_post_id="ingest_post_2",
                        author=NormalizedProfile(
                            platform_user_id="ingest_uid_2",
                            username="bob_xyz", name="Bob", bio="DTC brand", followers=1200
                        ),
                        text="ROAS dropped below 2x",
                        posted_at=datetime.now(timezone.utc)
                    ),
                ]
            def fetch_profile(self, username):
                return None

        from core.ingestion import IngestionService
        with Session(engine) as session:
            ingestion = IngestionService(MockScraper())
            posts = ingestion.run_ingestion(query="test", session=session, limit=10)

            assert len(posts) == 2
            assert posts[0].profile.username == "alice_abc"
            assert posts[1].profile.username == "bob_xyz"
            assert posts[0].profile.platform_user_id == "ingest_uid_1"
            assert posts[1].profile.platform_user_id == "ingest_uid_2"


# ============================================================
# 4. DUPLICATE HANDLING TESTS
# ============================================================

class TestDuplicateHandling:
    """Tests for deduplication of posts and profiles."""

    def setup_method(self):
        setup_db()

    def test_duplicate_post_id_skipped(self):
        """Duplicate post IDs should not create duplicate records."""
        class MockScraper:
            def search_posts(self, query, limit=100):
                return [
                    NormalizedPost(
                        platform_post_id="dup_post_1",
                        author=NormalizedProfile(
                            platform_user_id="dup_user_1",
                            username="dupuser", name="Dup", followers=100
                        ),
                        text="First post about Meta ads",
                        posted_at=datetime.now(timezone.utc)
                    ),
                    NormalizedPost(
                        platform_post_id="dup_post_1",  # Same ID
                        author=NormalizedProfile(
                            platform_user_id="dup_user_1",
                            username="dupuser", name="Dup", followers=100
                        ),
                        text="Same post again",
                        posted_at=datetime.now(timezone.utc)
                    ),
                ]
            def fetch_profile(self, username):
                return None

        from core.ingestion import IngestionService
        with Session(engine) as session:
            ingestion = IngestionService(MockScraper())
            posts = ingestion.run_ingestion(query="test", session=session, limit=10)
            assert len(posts) == 1, "Duplicate post should be skipped"

    def test_same_author_different_posts(self):
        """Same author creating multiple posts should reuse profile."""
        class MockScraper:
            def search_posts(self, query, limit=100):
                return [
                    NormalizedPost(
                        platform_post_id="same_author_post_1",
                        author=NormalizedProfile(
                            platform_user_id="same_uid",
                            username="sameuser", name="Same", followers=500
                        ),
                        text="First post about ROAS",
                        posted_at=datetime.now(timezone.utc)
                    ),
                    NormalizedPost(
                        platform_post_id="same_author_post_2",
                        author=NormalizedProfile(
                            platform_user_id="same_uid",
                            username="sameuser", name="Same", followers=500
                        ),
                        text="Second post about CPA",
                        posted_at=datetime.now(timezone.utc)
                    ),
                ]
            def fetch_profile(self, username):
                return None

        from core.ingestion import IngestionService
        with Session(engine) as session:
            ingestion = IngestionService(MockScraper())
            posts = ingestion.run_ingestion(query="test", session=session, limit=10)

            assert len(posts) == 2
            profiles = session.exec(select(SocialProfile)).all()
            assert len(profiles) == 1, "Same author should reuse profile"
            assert posts[0].profile_id == posts[1].profile_id


# ============================================================
# 5. SEARCH JOB LIFECYCLE TESTS
# ============================================================

class TestSearchJobLifecycle:
    """Tests for SearchJob state transitions."""

    def setup_method(self):
        setup_db()

    def test_lifecycle_pending_to_completed(self):
        """Job should transition PENDING → FETCHING → ANALYZING → COMPLETED."""
        class MockScraper:
            def search_posts(self, query, limit=100):
                return [NormalizedPost(
                    platform_post_id="lifecycle_post",
                    author=NormalizedProfile(
                        platform_user_id="lifecycle_user",
                        username="lifecycle_user", name="Lifecycle", followers=100
                    ),
                    text="Test lifecycle post",
                    posted_at=datetime.now(timezone.utc)
                )]
            def fetch_profile(self, username):
                return None

        class MockPipeline:
            def analyze_post(self, post):
                class R:
                    pain_category = "ROAS Decline"
                    pain_evidence = "test"
                    intent_level = "HIGH"
                    company_fit = "MEDIUM"
                    spotnxt_fit = "HIGH"
                    reasoning = "test"
                    disqualification_reason = None
                return {"status": "success", "ai_result": R(), "score": 75,
                        "breakdown": {"pain": 25}, "disqualification_reason": None}

        with Session(engine) as session:
            job = SearchJob(keyword="lifecycle test", status="PENDING")
            session.add(job)
            session.commit()
            job_id = job.id

        orchestrator = WorkflowOrchestrator(scraper=MockScraper(), ai_pipeline=MockPipeline())
        orchestrator.process_job(job_id)

        with Session(engine) as session:
            job = session.get(SearchJob, job_id)
            assert job.status == "COMPLETED"
            assert job.completed_at is not None
            assert job.posts_fetched == 1

    def test_scraper_failure_marks_failed(self):
        """Scraper error should mark job as FAILED with error message."""
        class FailingScraper:
            def search_posts(self, query, limit=100):
                raise ScraperError("Connection timeout")
            def fetch_profile(self, username):
                return None

        with Session(engine) as session:
            job = SearchJob(keyword="fail test", status="PENDING")
            session.add(job)
            session.commit()
            job_id = job.id

        orchestrator = WorkflowOrchestrator(scraper=FailingScraper(), ai_pipeline=MagicMock())
        orchestrator.process_job(job_id)

        with Session(engine) as session:
            job = session.get(SearchJob, job_id)
            assert job.status == "FAILED"
            assert "Connection timeout" in job.error_message
            assert job.completed_at is not None

    def test_non_pending_job_skipped(self):
        """Non-PENDING jobs should be skipped."""
        with Session(engine) as session:
            job = SearchJob(keyword="already done", status="COMPLETED")
            session.add(job)
            session.commit()
            job_id = job.id

        orchestrator = WorkflowOrchestrator(scraper=MagicMock(), ai_pipeline=MagicMock())
        orchestrator.process_job(job_id)

        with Session(engine) as session:
            job = session.get(SearchJob, job_id)
            assert job.status == "COMPLETED"  # Unchanged    def test_completed_at_is_set(self):
        """completed_at should be set correctly on completion."""
        with Session(engine) as session:
            job = SearchJob(keyword="tz test", status="PENDING")
            session.add(job)
            session.commit()
            job_id = job.id
    
        class MockScraper:
            def search_posts(self, query, limit=100):
                return []
            def fetch_profile(self, username):
                return None
    
        before = datetime.now(timezone.utc)
        orchestrator = WorkflowOrchestrator(scraper=MockScraper(), ai_pipeline=MagicMock())
        orchestrator.process_job(job_id)
        after = datetime.now(timezone.utc)
    
        with Session(engine) as session:
            job = session.get(SearchJob, job_id)
            assert job.completed_at is not None
            # Empty scraper returns 0 posts → job is correctly marked FAILED
            assert job.status == "FAILED"


# ============================================================
# 6. API TESTS
# ============================================================

class TestAPI:
    """Tests for API endpoints."""

    def setup_method(self):
        setup_db()

    def _seed_data(self):
        with Session(engine) as session:
            p1 = SocialProfile(platform_user_id="api_uid1", username="high_score_user", name="High", followers=5000)
            p2 = SocialProfile(platform_user_id="api_uid2", username="low_score_user", name="Low", followers=100)
            p3 = SocialProfile(platform_user_id="api_uid3", username="no_analysis_user", name="None", followers=200)
            session.add_all([p1, p2, p3])
            session.commit()
            session.refresh(p1)
            session.refresh(p2)
            session.refresh(p3)

            post1 = Post(platform_post_id="api_post1", profile_id=p1.id,
                         text="ROAS declining fast", posted_at=datetime.now(timezone.utc),
                         metrics_json='{"likes": 50, "replies": 10, "reposts": 5, "views": 1000}')
            post2 = Post(platform_post_id="api_post2", profile_id=p2.id,
                         text="Ads are okay", posted_at=datetime.now(timezone.utc))
            post3 = Post(platform_post_id="api_post3", profile_id=p3.id,
                         text="Unanalyzed post", posted_at=datetime.now(timezone.utc))
            session.add_all([post1, post2, post3])
            session.commit()
            session.refresh(post1)
            session.refresh(post2)

            a1 = ProspectAnalysis(
                post=post1, profile_id=p1.id,
                pain_category="ROAS Decline", pain_evidence="ROAS declining",
                intent_level="HIGH", company_fit="HIGH", spotnxt_fit="HIGH",
                total_score=95, reasoning="Clear pain", score_breakdown='{"pain": 25}'
            )
            a2 = ProspectAnalysis(
                post=post2, profile_id=p2.id,
                pain_category="None", pain_evidence="None",
                intent_level="LOW", company_fit="LOW", spotnxt_fit="LOW",
                total_score=15, reasoning="No real intent", score_breakdown='{}'
            )
            session.add_all([a1, a2])
            session.commit()

    def test_filter_min_score(self):
        self._seed_data()
        client = TestClient(app)
        res = client.get("/api/prospects?status=analyzed&min_score=50")
        data = res.json()
        assert len(data) == 1
        assert data[0]["analysis"]["total_score"] == 95

    def test_filter_intent_level(self):
        self._seed_data()
        client = TestClient(app)
        res = client.get("/api/prospects?status=analyzed&intent_level=HIGH")
        data = res.json()
        assert len(data) == 1
        assert data[0]["profile"]["username"] == "high_score_user"

    def test_filter_pain_category(self):
        self._seed_data()
        client = TestClient(app)
        res = client.get("/api/prospects?status=analyzed&pain_category=ROAS%20Decline")
        data = res.json()
        assert len(data) == 1
        assert data[0]["analysis"]["pain_category"] == "ROAS Decline"

    def test_filter_spotnxt_fit(self):
        self._seed_data()
        client = TestClient(app)
        res = client.get("/api/prospects?status=analyzed&spotnxt_fit=HIGH")
        data = res.json()
        assert len(data) == 1
        assert data[0]["analysis"]["spotnxt_fit"] == "HIGH"

    def test_status_unanalyzed(self):
        self._seed_data()
        client = TestClient(app)
        res = client.get("/api/prospects?status=unanalyzed")
        data = res.json()
        assert len(data) == 1
        assert data[0]["profile"]["username"] == "no_analysis_user"
        assert data[0]["analysis"] is None

    def test_status_all(self):
        self._seed_data()
        client = TestClient(app)
        res = client.get("/api/prospects?status=all")
        data = res.json()
        assert len(data) == 3

    def test_json_profile_url(self):
        self._seed_data()
        client = TestClient(app)
        res = client.get("/api/prospects?status=analyzed&min_score=50")
        data = res.json()
        assert data[0]["profile"]["profile_url"] == "https://x.com/high_score_user"

    def test_json_post_metrics(self):
        self._seed_data()
        client = TestClient(app)
        res = client.get("/api/prospects?status=analyzed&min_score=50")
        data = res.json()
        assert data[0]["post"]["likes"] == 50
        assert data[0]["post"]["replies"] == 10

    def test_json_disqualification_reason(self):
        self._seed_data()
        client = TestClient(app)
        res = client.get("/api/prospects?status=analyzed")
        # Check that the field exists in the response
        for item in res.json():
            assert "disqualification_reason" in item["analysis"]


# ============================================================
# 7. CSV EXPORT TESTS
# ============================================================

class TestCSVExport:
    """Tests for CSV export quality."""

    def setup_method(self):
        setup_db()

    def _seed_data(self):
        with Session(engine) as session:
            p = SocialProfile(
                platform_user_id="csv_uid", username="csv_user", name="CSV Name",
                bio="Ecom founder", location="NYC", website="https://example.com",
                followers=3000
            )
            session.add(p)
            session.commit()
            session.refresh(p)

            post = Post(
                platform_post_id="csv_post", profile_id=p.id,
                text="Meta ROAS is dropping fast", posted_at=datetime.now(timezone.utc),
                url="https://x.com/csv_user/status/123",
                metrics_json='{"likes": 42, "replies": 8, "reposts": 3, "views": 2500}'
            )
            session.add(post)
            session.commit()
            session.refresh(post)

            analysis = ProspectAnalysis(
                post=post, profile_id=p.id,
                pain_category="ROAS Decline", pain_evidence="ROAS dropping",
                intent_level="HIGH", company_fit="HIGH", spotnxt_fit="HIGH",
                total_score=88, reasoning="Strong prospect",
                score_breakdown='{"pain": 25, "intent": 20}',
                disqualification_reason=None
            )
            session.add(analysis)
            session.commit()

    def test_csv_has_all_columns(self):
        self._seed_data()
        client = TestClient(app)
        res = client.get("/api/prospects/csv?status=analyzed")
        content = res.content.decode("utf-8")
        reader = csv.reader(StringIO(content))
        header = next(reader)
        expected_cols = [
            "Score", "Username", "Name", "Profile URL", "Followers",
            "Bio", "Website", "Location",
            "Post Text", "Post URL", "Posted At",
            "Likes", "Replies", "Reposts", "Views",
            "Pain Category", "Pain Evidence", "Intent Level",
            "Company Fit", "Spotnxt Fit", "Score Breakdown",
            "Reasoning", "Disqualification Reason", "Analyzed At"
        ]
        assert header == expected_cols

    def test_csv_correct_profile_mapping(self):
        self._seed_data()
        client = TestClient(app)
        res = client.get("/api/prospects/csv?status=analyzed")
        content = res.content.decode("utf-8")
        reader = csv.reader(StringIO(content))
        next(reader)  # skip header
        row = next(reader)
        assert row[1] == "csv_user"  # Username
        assert row[3] == "https://x.com/csv_user"  # Profile URL

    def test_csv_has_metrics(self):
        self._seed_data()
        client = TestClient(app)
        res = client.get("/api/prospects/csv?status=analyzed")
        content = res.content.decode("utf-8")
        reader = csv.reader(StringIO(content))
        next(reader)  # skip header
        row = next(reader)
        assert row[11] == "42"  # Likes
        assert row[12] == "8"   # Replies
        assert row[13] == "3"   # Reposts
        assert row[14] == "2500"  # Views

    def test_csv_no_secrets_exposed(self):
        """CSV should not contain any API keys or tokens."""
        self._seed_data()
        client = TestClient(app)
        res = client.get("/api/prospects/csv?status=all")
        content = res.content.decode("utf-8")
        # Check no secrets leak
        assert "placeholder_token" not in content
        assert "placeholder_azure_key" not in content
        assert "placeholder_endpoint" not in content


# ============================================================
# 8. WORKER EXCEPTION HANDLING TESTS
# ============================================================

class TestWorkerRobustness:
    """Tests for worker resilience."""

    def setup_method(self):
        setup_db()

    def test_individual_post_failure_doesnt_crash_job(self):
        """If one post fails analysis, the rest should still be processed."""
        class MockScraper:
            def search_posts(self, query, limit=100):
                return [
                    NormalizedPost(
                        platform_post_id="robust_post_1",
                        author=NormalizedProfile(
                            platform_user_id="robust_user_1",
                            username="user1", name="User 1", followers=100
                        ),
                        text="Good post about Meta ads",
                        posted_at=datetime.now(timezone.utc)
                    ),
                    NormalizedPost(
                        platform_post_id="robust_post_2",
                        author=NormalizedProfile(
                            platform_user_id="robust_user_2",
                            username="user2", name="User 2", followers=200
                        ),
                        text="Another good post",
                        posted_at=datetime.now(timezone.utc)
                    ),
                ]
            def fetch_profile(self, username):
                return None

        call_count = 0
        class FlakyPipeline:
            def analyze_post(self, post):
                nonlocal call_count
                call_count += 1
                if call_count == 1:
                    raise Exception("Transient LLM error")
                class R:
                    pain_category = "ROAS Decline"
                    pain_evidence = "test"
                    intent_level = "HIGH"
                    company_fit = "MEDIUM"
                    spotnxt_fit = "HIGH"
                    reasoning = "test"
                    disqualification_reason = None
                return {"status": "success", "ai_result": R(), "score": 75,
                        "breakdown": {}, "disqualification_reason": None}

        with Session(engine) as session:
            job = SearchJob(keyword="robust test", status="PENDING")
            session.add(job)
            session.commit()
            job_id = job.id

        orchestrator = WorkflowOrchestrator(scraper=MockScraper(), ai_pipeline=FlakyPipeline())
        orchestrator.process_job(job_id)

        with Session(engine) as session:
            job = session.get(SearchJob, job_id)
            assert job.status == "COMPLETED"
            # At least one post should have been analyzed successfully
            analyses = session.exec(select(ProspectAnalysis)).all()
            assert len(analyses) >= 1


# ============================================================
# 9. END-TO-END SCORING QUALITY TEST
# ============================================================

class TestScoringQuality:
    """Tests that verify scoring produces commercially sensible results."""

    def setup_method(self):
        setup_db()

    def test_relevant_post_gets_meaningful_score(self):
        """A post about Meta Ads creative fatigue should NOT get score 0."""
        result = AIAnalysisResult(
            is_relevant=True,
            is_icp=False,
            company_fit="LOW",
            pain_category="Creative Fatigue",
            pain_evidence="Creative fatigue is killing our ROAS",
            intent_level="MEDIUM",
            spotnxt_fit="HIGH",
            reasoning="Relevant creative fatigue discussion"
        )
        score_data = calculate_score(result, hours_since_post=24)
        # Should be meaningful, not 0
        assert score_data["total"] >= 25, f"Expected score >= 25, got {score_data['total']}"

    def test_high_value_prospect_scores_high(self):
        """The ideal prospect (ROAS decline, HIGH intent, HIGH fit) should score 85+."""
        result = AIAnalysisResult(
            is_relevant=True,
            is_icp=True,
            company_fit="HIGH",
            pain_category="ROAS Decline",
            pain_evidence="ROAS dropped from 4.2x to 1.8x overnight",
            intent_level="HIGH",
            spotnxt_fit="HIGH",
            reasoning="High-intent ROAS problem"
        )
        score_data = calculate_score(result, hours_since_post=6)
        assert score_data["total"] >= 85

    def test_irrelevant_gets_zero(self):
        """Completely irrelevant post should score 0."""
        result = AIAnalysisResult(
            is_relevant=False,
            is_icp=False,
            company_fit="LOW",
            pain_category="None",
            pain_evidence="None",
            intent_level="LOW",
            spotnxt_fit="LOW",
            reasoning="Irrelevant"
        )
        score_data = calculate_score(result, hours_since_post=48)
        assert score_data["total"] == 0

    def test_medium_prospect_scores_middle(self):
        """Medium intent + medium fit should score in the middle range."""
        result = AIAnalysisResult(
            is_relevant=True,
            is_icp=True,
            company_fit="MEDIUM",
            pain_category="CPA Increase",
            pain_evidence="CPA rising",
            intent_level="MEDIUM",
            spotnxt_fit="MEDIUM",
            reasoning="Medium prospect"
        )
        score_data = calculate_score(result, hours_since_post=48)
        assert 40 <= score_data["total"] <= 75, f"Expected 40-75, got {score_data['total']}"


# ============================================================
# 10. API RESPONSE STRUCTURE TEST
# ============================================================

class TestAPIResponseStructure:
    """Tests for API response completeness."""

    def setup_method(self):
        setup_db()

    def test_prospect_response_has_all_fields(self):
        with Session(engine) as session:
            p = SocialProfile(
                platform_user_id="struct_uid", username="struct_user",
                name="Struct", bio="Bio text", location="NYC",
                website="https://example.com", followers=1500
            )
            session.add(p)
            session.commit()
            session.refresh(p)

            post = Post(
                platform_post_id="struct_post", profile_id=p.id,
                text="Test post", posted_at=datetime.now(timezone.utc),
                url="https://x.com/struct_user/status/999",
                metrics_json='{"likes": 10, "replies": 2, "reposts": 1, "views": 500}'
            )
            session.add(post)
            session.commit()
            session.refresh(post)

            analysis = ProspectAnalysis(
                post=post, profile_id=p.id,
                pain_category="ROAS Decline", pain_evidence="Evidence",
                intent_level="HIGH", company_fit="HIGH", spotnxt_fit="HIGH",
                total_score=80, reasoning="Good prospect",
                score_breakdown='{"pain": 25}',
                disqualification_reason=None
            )
            session.add(analysis)
            session.commit()

        client = TestClient(app)
        res = client.get("/api/prospects?status=analyzed")
        data = res.json()
        assert len(data) == 1

        item = data[0]
        # Profile fields
        assert "username" in item["profile"]
        assert "name" in item["profile"]
        assert "followers" in item["profile"]
        assert "bio" in item["profile"]
        assert "website" in item["profile"]
        assert "location" in item["profile"]
        assert "profile_url" in item["profile"]

        # Post fields
        assert "id" in item["post"]
        assert "text" in item["post"]
        assert "url" in item["post"]
        assert "posted_at" in item["post"]
        assert "likes" in item["post"]
        assert "replies" in item["post"]
        assert "reposts" in item["post"]
        assert "views" in item["post"]

        # Analysis fields
        assert "total_score" in item["analysis"]
        assert "pain_category" in item["analysis"]
        assert "pain_evidence" in item["analysis"]
        assert "intent_level" in item["analysis"]
        assert "company_fit" in item["analysis"]
        assert "spotnxt_fit" in item["analysis"]
        assert "reasoning" in item["analysis"]
        assert "score_breakdown" in item["analysis"]
        assert "disqualification_reason" in item["analysis"]
        assert "analyzed_at" in item["analysis"]


# ============================================================
# 11. REGRESSION: Apify returns 10 → 10 Posts → analyses → COMPLETED
# ============================================================

class TestApifyRegression:
    """Regression test: Apify returns 10 tweets → 10 Posts persisted → analyses created → COMPLETED."""

    def setup_method(self):
        setup_db()

    def test_apify_10_tweets_persisted_and_analyzed(self):
        """
        Simulates Apify returning 10 tweets. Verifies:
        - 10 Posts persisted
        - Analyses created for valid posts
        - SearchJob = COMPLETED
        - No secrets in output
        """
        # Simulate 10 Apify tweets with different authors
        mock_posts = [
            NormalizedPost(
                platform_post_id=f"tweet_{i}",
                author=NormalizedProfile(
                    platform_user_id=f"uid_{i}",
                    username=f"user_{i}",
                    name=f"User {i}",
                    bio="E-commerce founder" if i < 5 else "Agency owner",
                    followers=1000 * (i + 1)
                ),
                text=f"Meta ads ROAS is dropping for my brand, need help with campaign optimization" if i < 8 else "I love football",
                posted_at=datetime.now(timezone.utc),
                url=f"https://x.com/user_{i}/status/{1000 + i}",
                likes=i * 10,
                replies=i * 2,
                reposts=i,
                views=i * 100
            )
            for i in range(10)
        ]

        class MockScraper:
            def search_posts(self, query, limit=100):
                return mock_posts
            def fetch_profile(self, username):
                return None

        call_count = 0
        class MockPipeline:
            def analyze_post(self, post):
                nonlocal call_count
                call_count += 1
                if "football" in post.text:
                    return {
                        "status": "success",
                        "ai_result": AIAnalysisResult(
                            is_relevant=False, is_icp=False, company_fit="LOW",
                            pain_category="None", pain_evidence="None",
                            intent_level="LOW", spotnxt_fit="LOW",
                            reasoning="Irrelevant"
                        ),
                        "score": 0,
                        "breakdown": {"disqualified": True},
                        "disqualification_reason": "Not related to advertising"
                    }
                return {
                    "status": "success",
                    "ai_result": AIAnalysisResult(
                        is_relevant=True, is_icp=True, company_fit="MEDIUM",
                        pain_category="ROAS Decline",
                        pain_evidence="ROAS dropping",
                        intent_level="MEDIUM",
                        spotnxt_fit="HIGH",
                        reasoning="Relevant"
                    ),
                    "score": 70,
                    "breakdown": {"pain": 25},
                    "disqualification_reason": None
                }

        with Session(engine) as session:
            job = SearchJob(keyword="apify regression test", status="PENDING")
            session.add(job)
            session.commit()
            job_id = job.id

        orchestrator = WorkflowOrchestrator(scraper=MockScraper(), ai_pipeline=MockPipeline())
        orchestrator.process_job(job_id)

        with Session(engine) as session:
            job = session.get(SearchJob, job_id)
            posts = session.exec(select(Post)).all()
            analyses = session.exec(select(ProspectAnalysis)).all()

            # Verify: job completed
            assert job.status == "COMPLETED", f"Job should be COMPLETED, got {job.status}"

            # Verify: all 10 posts persisted
            assert len(posts) == 10, f"Expected 10 posts, got {len(posts)}"
            assert job.posts_fetched == 10, f"Job posts_fetched should be 10, got {job.posts_fetched}"

            # Verify: analyses created (10 posts - 1 irrelevant = 9 analyzed, plus 1 with score 0)
            assert len(analyses) == 10, f"Expected 10 analyses, got {len(analyses)}"

            # Verify: correct author/profile mapping
            for post in posts:
                assert post.profile is not None, f"Post {post.platform_post_id} has no profile"
                assert post.profile.username != "", f"Post {post.platform_post_id} has empty username"
                # Each post's profile username should match the expected pattern
                expected_num = post.platform_post_id.split('_')[1]
                assert post.profile.username == f"user_{expected_num}", \
                    f"Post {post.platform_post_id} has wrong profile: {post.profile.username}"

            # Verify: scores are meaningful for relevant posts
            relevant_analyses = [a for a in analyses if a.total_score > 0]
            assert len(relevant_analyses) >= 8, f"Expected >= 8 relevant analyses, got {len(relevant_analyses)}"

            # Verify: irrelevant post scored 0
            zero_score = [a for a in analyses if a.total_score == 0]
            assert len(zero_score) >= 1, "Expected at least 1 zero-score (irrelevant) post"

            # Verify: no secrets in analysis reasoning
            for a in analyses:
                assert "placeholder_token" not in (a.reasoning or "")
                assert "placeholder_azure_key" not in (a.reasoning or "")


# ============================================================
# 12. APIFY SCHEMA NORMALIZATION TESTS
# ============================================================

class TestApifySchemaNormalization:
    """Tests for the actual Apify actor response schema."""

    def test_current_apify_schema_with_twitterId(self):
        """Test with the actual Apify actor schema: author has twitterId."""
        from scrapers.apify_provider import ApifyXScraper
        scraper = ApifyXScraper.__new__(ApifyXScraper)  # bypass __init__
        
        raw_item = {
            "type": "tweet",
            "tweetId": "2090105778414010845",
            "id": "2090105778414010845",
            "text": "Meta ads ROAS is declining fast",
            "fullText": "Meta ads ROAS is declining fast",
            "url": "https://x.com/pengennyetir/status/2090105778414010845",
            "createdAt": "2026-08-19T10:00:00.000Z",
            "likeCount": 15,
            "replyCount": 3,
            "retweetCount": 2,
            "viewCount": 500,
            "author": {
                "type": "user",
                "userName": "pengennyetir",
                "twitterId": "123456789",
                "name": "Test User",
                "followers": 5000,
                "following": 200
            }
        }
        
        result = scraper._map_post(raw_item)
        assert result is not None
        assert result.platform_post_id == "2090105778414010845"
        assert result.author.username == "pengennyetir"
        assert result.author.platform_user_id == "123456789"
        assert result.text == "Meta ads ROAS is declining fast"
        assert result.likes == 15
        assert result.views == 500

    def test_twitterId_missing_username_fallback(self):
        """When twitterId is missing, use username as identifier."""
        from scrapers.apify_provider import ApifyXScraper
        scraper = ApifyXScraper.__new__(ApifyXScraper)
        
        raw_item = {
            "type": "tweet",
            "tweetId": "2090058805287469135",
            "text": "Creative fatigue killing our ROAS",
            "fullText": "Creative fatigue killing our ROAS",
            "url": "https://x.com/nickmarketeer/status/2090058805287469135",
            "createdAt": "2026-08-19T08:00:00.000Z",
            "likeCount": 5,
            "replyCount": 1,
            "retweetCount": 0,
            "viewCount": 200,
            "author": {
                "type": "user",
                "userName": "nickmarketeer",
                "twitterId": "",  # Empty twitterId
                "name": "Nick Marketer",
                "followers": 3000,
                "following": 150
            }
        }
        
        result = scraper._map_post(raw_item)
        assert result is not None
        assert result.author.username == "nickmarketeer"
        # Should use username as fallback ID
        assert result.author.platform_user_id == "username_nickmarketeer"

    def test_missing_tweetId_rejected(self):
        """Items without tweetId should be rejected."""
        from scrapers.apify_provider import ApifyXScraper
        scraper = ApifyXScraper.__new__(ApifyXScraper)
        
        raw_item = {
            "type": "tweet",
            # No tweetId
            "text": "Some text",
            "author": {"userName": "user1", "twitterId": "123"}
        }
        
        result = scraper._map_post(raw_item)
        assert result is None

    def test_apify_error_object_rejected(self):
        """Apify error objects should be rejected gracefully."""
        from scrapers.apify_provider import ApifyXScraper
        scraper = ApifyXScraper.__new__(ApifyXScraper)
        
        raw_item = {
            "type": "error",
            "error": "Invalid JSON from GraphQL API",
            "message": "Search failed"
        }
        
        result = scraper._map_post(raw_item)
        assert result is None

    def test_mixed_valid_and_error_objects(self):
        """Mixed valid tweets + error objects should normalize only valid ones."""
        from scrapers.apify_provider import ApifyXScraper
        scraper = ApifyXScraper.__new__(ApifyXScraper)
        
        items = [
            {
                "type": "tweet", "tweetId": "111",
                "text": "Valid tweet about Meta ads",
                "fullText": "Valid tweet about Meta ads",
                "author": {"userName": "valid_user", "twitterId": "uid1", "name": "Valid", "followers": 100}
            },
            {
                "type": "error", "error": "GraphQL error", "message": "Failed"
            },
            {
                "type": "tweet", "tweetId": "222",
                "text": "Another valid tweet",
                "fullText": "Another valid tweet",
                "author": {"userName": "another_user", "twitterId": "uid2", "name": "Another", "followers": 200}
            },
            {
                "type": "tweet", "tweetId": "333",
                "text": "Tweet with empty twitterId",
                "fullText": "Tweet with empty twitterId",
                "author": {"userName": "no_id_user", "twitterId": "", "name": "No ID", "followers": 50}
            },
        ]
        
        normalized = [scraper._map_post(item) for item in items]
        valid = [p for p in normalized if p is not None]
        
        assert len(valid) == 3, f"Expected 3 valid posts, got {len(valid)}"
        assert valid[0].author.username == "valid_user"
        assert valid[1].author.username == "another_user"
        assert valid[2].author.platform_user_id == "username_no_id_user"

    def test_fullText_preferred_over_text(self):
        """fullText should be preferred over text."""
        from scrapers.apify_provider import ApifyXScraper
        scraper = ApifyXScraper.__new__(ApifyXScraper)
        
        raw_item = {
            "type": "tweet", "tweetId": "999",
            "text": "Short",
            "fullText": "This is the full text with complete tweet content about Meta ads",
            "author": {"userName": "ft_user", "twitterId": "uid_ft", "name": "FT", "followers": 100}
        }
        
        result = scraper._map_post(raw_item)
        assert result is not None
        assert result.text == "This is the full text with complete tweet content about Meta ads"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
