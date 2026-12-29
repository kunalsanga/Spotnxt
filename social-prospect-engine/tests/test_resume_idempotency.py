"""
Regression tests for workflow resume/idempotency.

CASE A: 0 posts exist at all → FAILED
CASE B: 10 posts exist, 10 analyses exist, Apify returns duplicates → COMPLETED idempotently
CASE C: 10 posts exist, 7 analyses exist, Apify returns duplicates → analyze remaining 3 → COMPLETED
CASE D: Apify returns new posts AND existing unanalyzed posts → analyze both sets
CASE E: One LLM analysis fails → do not duplicate successful analyses → preserve clear failure state

MOST IMPORTANT: The 10-post / 7-analysis / retry-to-10-analysis scenario.
"""
import json
import logging
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest
from sqlmodel import Session, select, SQLModel

from core.database import engine
from core.workflow import WorkflowOrchestrator
from models.prospect import SearchJob, Post, SocialProfile, ProspectAnalysis
from scrapers.base import NormalizedPost, NormalizedProfile
from scrapers.exceptions import ScraperError

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def setup_db():
    SQLModel.metadata.drop_all(engine)
    SQLModel.metadata.create_all(engine)


class MockScraper:
    """Mock scraper that returns configurable posts."""
    def __init__(self, posts=None):
        self._posts = posts or []

    def search_posts(self, query: str, limit: int = 100):
        return self._posts

    def fetch_profile(self, username: str):
        return None


class MockPipeline:
    """Mock AI pipeline that returns successful analysis."""
    def analyze_post(self, post):
        class R:
            pain_category = "ROAS Decline"
            pain_evidence = f"Mock analysis for {post.platform_post_id}"
            intent_level = "HIGH"
            company_fit = "MEDIUM"
            spotnxt_fit = "HIGH"
            reasoning = f"Mock reasoning for {post.platform_post_id}"
            disqualification_reason = None

        return {
            "status": "success",
            "ai_result": R(),
            "score": 75,
            "breakdown": {"pain": 25, "intent": 20, "icp": 25, "fit": 15},
            "disqualification_reason": None,
        }


class FlakyPipeline:
    """Mock AI pipeline that fails on specific post IDs."""
    def __init__(self, fail_on_ids=None):
        self._fail_on_ids = fail_on_ids or []

    def analyze_post(self, post):
        if post.platform_post_id in self._fail_on_ids:
            return {"status": "error", "ai_result": None, "score": 0, "breakdown": {}}

        class R:
            pain_category = "ROAS Decline"
            pain_evidence = f"Mock analysis for {post.platform_post_id}"
            intent_level = "HIGH"
            company_fit = "MEDIUM"
            spotnxt_fit = "HIGH"
            reasoning = f"Mock reasoning for {post.platform_post_id}"
            disqualification_reason = None

        return {
            "status": "success",
            "ai_result": R(),
            "score": 75,
            "breakdown": {"pain": 25, "intent": 20, "icp": 25, "fit": 15},
            "disqualification_reason": None,
        }


def _create_posts_and_analyses(session, n_posts=10, n_analyses=7):
    """
    Helper: Create n_posts posts in DB, with n_analyses having ProspectAnalysis records.
    Returns (profile, posts, analyzed_posts)
    """
    profile = SocialProfile(
        platform_user_id="test_user_1",
        username="test_user",
        name="Test User",
        bio="E-commerce founder",
        followers=5000,
    )
    session.add(profile)
    session.commit()
    session.refresh(profile)

    posts = []
    for i in range(n_posts):
        post = Post(
            platform_post_id=f"tweet_{i}",
            profile_id=profile.id,
            text=f"Meta ads ROAS is dropping for brand {i}, need help with campaigns",
            posted_at=datetime.now(timezone.utc),
            url=f"https://x.com/test_user/status/{i}",
            metrics_json=json.dumps({"likes": i * 10, "replies": i * 2, "reposts": i, "views": i * 100}),
        )
        session.add(post)
        session.commit()
        session.refresh(post)
        posts.append(post)

    analyzed_posts = []
    for i in range(n_analyses):
        pa = ProspectAnalysis(
            post_id=posts[i].id,
            profile_id=profile.id,
            pain_category="ROAS Decline",
            pain_evidence=f"Analysis for tweet_{i}",
            intent_level="HIGH",
            company_fit="MEDIUM",
            spotnxt_fit="HIGH",
            total_score=75,
            score_breakdown=json.dumps({"pain": 25}),
            reasoning=f"Mock reasoning for tweet_{i}",
        )
        session.add(pa)
        session.commit()
        analyzed_posts.append(posts[i])

    return profile, posts, analyzed_posts


def _make_normalized_posts(n=10, offset=0):
    """Helper: Create n NormalizedPost objects that Apify would return."""
    return [
        NormalizedPost(
            platform_post_id=f"tweet_{i}",
            author=NormalizedProfile(
                platform_user_id="test_user_1",
                username="test_user",
                name="Test User",
                bio="E-commerce founder",
                followers=5000,
            ),
            text=f"Meta ads ROAS is dropping for brand {i}, need help with campaigns",
            posted_at=datetime.now(timezone.utc),
            url=f"https://x.com/test_user/status/{i}",
            likes=i * 10,
            replies=i * 2,
            reposts=i,
            views=i * 100,
        )
        for i in range(offset, offset + n)
    ]


# ============================================================
# CASE A: 0 posts exist at all → FAILED
# ============================================================
class TestCaseA:
    """CASE A: Empty DB + empty scraper → FAILED"""

    def setup_method(self):
        setup_db()

    def test_case_a_empty_db_empty_scraper(self):
        """No posts in DB, scraper returns 0 posts → job FAILED."""
        scraper = MockScraper(posts=[])

        with Session(engine) as session:
            job = SearchJob(keyword="empty query", status="PENDING")
            session.add(job)
            session.commit()
            job_id = job.id

        orchestrator = WorkflowOrchestrator(scraper=scraper, ai_pipeline=MockPipeline())
        orchestrator.process_job(job_id)

        with Session(engine) as session:
            job = session.get(SearchJob, job_id)
            assert job.status == "FAILED", f"Expected FAILED, got {job.status}"
            assert "No posts found" in (job.error_message or "")

            posts = session.exec(select(Post)).all()
            analyses = session.exec(select(ProspectAnalysis)).all()
            assert len(posts) == 0
            assert len(analyses) == 0

    def test_case_a_empty_db_zero_posts_from_scraper(self):
        """Scraper returns posts but all fail validation → 0 posts persisted → FAILED."""
        # Scraper returns posts that all fail validation (empty text)
        bad_posts = [
            NormalizedPost(
                platform_post_id="bad_1",
                author=NormalizedProfile(platform_user_id="u1", username="u1", name="U1"),
                text="",  # empty text → fails ingestion validation
                posted_at=datetime.now(timezone.utc),
            )
        ]
        scraper = MockScraper(posts=bad_posts)

        with Session(engine) as session:
            job = SearchJob(keyword="bad data", status="PENDING")
            session.add(job)
            session.commit()
            job_id = job.id

        orchestrator = WorkflowOrchestrator(scraper=scraper, ai_pipeline=MockPipeline())
        orchestrator.process_job(job_id)

        with Session(engine) as session:
            job = session.get(SearchJob, job_id)
            assert job.status == "FAILED"


# ============================================================
# CASE B: 10 posts exist, 10 analyses exist, duplicates → COMPLETED idempotently
# ============================================================
class TestCaseB:
    """CASE B: All posts already analyzed, Apify returns duplicates → COMPLETED"""

    def setup_method(self):
        setup_db()

    def test_case_b_all_analyzed_duplicates_returned(self):
        """10 posts + 10 analyses in DB, Apify returns same 10 → COMPLETED, no duplicates."""
        scraper = MockScraper(posts=_make_normalized_posts(10))

        with Session(engine) as session:
            _create_posts_and_analyses(session, n_posts=10, n_analyses=10)

        with Session(engine) as session:
            initial_posts = session.exec(select(Post)).all()
            initial_analyses = session.exec(select(ProspectAnalysis)).all()
            assert len(initial_posts) == 10
            assert len(initial_analyses) == 10

        with Session(engine) as session:
            job = SearchJob(keyword="resume test", status="PENDING")
            session.add(job)
            session.commit()
            job_id = job.id

        orchestrator = WorkflowOrchestrator(scraper=scraper, ai_pipeline=MockPipeline())
        orchestrator.process_job(job_id)

        with Session(engine) as session:
            job = session.get(SearchJob, job_id)
            posts = session.exec(select(Post)).all()
            analyses = session.exec(select(ProspectAnalysis)).all()

            assert job.status == "COMPLETED", f"Expected COMPLETED, got {job.status}"
            assert len(posts) == 10, f"Expected 10 posts (no duplicates), got {len(posts)}"
            assert len(analyses) == 10, f"Expected 10 analyses (no duplicates), got {len(analyses)}"

            # Verify no duplicate ProspectAnalysis records
            post_ids_with_analysis = [a.post_id for a in analyses]
            assert len(post_ids_with_analysis) == len(set(post_ids_with_analysis)), \
                "Duplicate ProspectAnalysis records detected!"


# ============================================================
# CASE C (THE KEY SCENARIO): 10 posts, 7 analyses, duplicates → analyze remaining 3
# ============================================================
class TestCaseC:
    """CASE C: 10 posts / 7 analyses / retry → analyze remaining 3 → COMPLETED"""

    def setup_method(self):
        setup_db()

    def test_case_c_7_of_10_analyzed_resume_completes(self):
        """
        THE MOST IMPORTANT TEST.

        Setup: 10 Posts in DB, 7 ProspectAnalysis records.
        Apify returns same 10 tweets (all duplicates → 0 new posts).

        Expected:
        - No duplicate Posts created
        - No duplicate ProspectAnalysis records
        - 3 missing analyses generated
        - Final: 10 Posts, 10 Analyses, 0 Unanalyzed
        - Job status = COMPLETED
        """
        scraper = MockScraper(posts=_make_normalized_posts(10))

        # Setup: 10 posts, 7 analyses
        with Session(engine) as session:
            _create_posts_and_analyses(session, n_posts=10, n_analyses=7)

        # Verify initial state
        with Session(engine) as session:
            all_posts = session.exec(select(Post)).all()
            all_analyses = session.exec(select(ProspectAnalysis)).all()
            assert len(all_posts) == 10, f"Setup: expected 10 posts, got {len(all_posts)}"
            assert len(all_analyses) == 7, f"Setup: expected 7 analyses, got {len(all_analyses)}"

            # Verify which posts are unanalyzed
            analyzed_post_ids = {a.post_id for a in all_analyses}
            unanalyzed = [p for p in all_posts if p.id not in analyzed_post_ids]
            assert len(unanalyzed) == 3, f"Setup: expected 3 unanalyzed, got {len(unanalyzed)}"

        # Create job
        with Session(engine) as session:
            job = SearchJob(keyword="retry test", status="PENDING")
            session.add(job)
            session.commit()
            job_id = job.id

        # Run the job (Apify returns same 10 → dedup = 0 new posts)
        orchestrator = WorkflowOrchestrator(scraper=scraper, ai_pipeline=MockPipeline())
        orchestrator.process_job(job_id)

        # Verify final state
        with Session(engine) as session:
            job = session.get(SearchJob, job_id)
            all_posts = session.exec(select(Post)).all()
            all_analyses = session.exec(select(ProspectAnalysis)).all()

            # Job should be COMPLETED
            assert job.status == "COMPLETED", f"Expected COMPLETED, got {job.status}"

            # Still exactly 10 posts (no duplicates)
            assert len(all_posts) == 10, f"Expected 10 posts, got {len(all_posts)}"

            # Now 10 analyses (7 existing + 3 new)
            assert len(all_analyses) == 10, f"Expected 10 analyses, got {len(all_analyses)}"

            # Zero unanalyzed posts
            analyzed_post_ids = {a.post_id for a in all_analyses}
            unanalyzed = [p for p in all_posts if p.id not in analyzed_post_ids]
            assert len(unanalyzed) == 0, f"Expected 0 unanalyzed, got {len(unanalyzed)}"

            # Verify no duplicate ProspectAnalysis records (post_id is unique)
            post_ids_in_analyses = [a.post_id for a in all_analyses]
            assert len(post_ids_in_analyses) == len(set(post_ids_in_analyses)), \
                "Duplicate ProspectAnalysis records detected!"

            logger.info(
                f"CASE C VERIFIED: {len(all_posts)} posts, "
                f"{len(all_analyses)} analyses, {len(unanalyzed)} unanalyzed, "
                f"status={job.status}"
            )

    def test_case_c_idempotent_second_run(self):
        """Run the same job twice — second run should be a no-op (all already analyzed)."""
        scraper = MockScraper(posts=_make_normalized_posts(10))

        with Session(engine) as session:
            _create_posts_and_analyses(session, n_posts=10, n_analyses=7)

        with Session(engine) as session:
            job = SearchJob(keyword="double retry", status="PENDING")
            session.add(job)
            session.commit()
            job_id = job.id

        orchestrator = WorkflowOrchestrator(scraper=scraper, ai_pipeline=MockPipeline())

        # First run: completes the 3 remaining
        orchestrator.process_job(job_id)

        with Session(engine) as session:
            job = session.get(SearchJob, job_id)
            assert job.status == "COMPLETED"
            analyses = session.exec(select(ProspectAnalysis)).all()
            assert len(analyses) == 10

        # Second run: job is COMPLETED, not PENDING → should be skipped
        orchestrator.process_job(job_id)

        with Session(engine) as session:
            job = session.get(SearchJob, job_id)
            analyses = session.exec(select(ProspectAnalysis)).all()
            assert job.status == "COMPLETED"  # unchanged
            assert len(analyses) == 10  # no new analyses


# ============================================================
# CASE D: Apify returns new posts AND existing unanalyzed posts
# ============================================================
class TestCaseD:
    """CASE D: Mix of new posts from Apify + existing unanalyzed posts → analyze both"""

    def setup_method(self):
        setup_db()

    def test_case_d_new_plus_existing_unanalyzed(self):
        """
        Setup: 5 posts in DB, 3 analyzed (2 unanalyzed).
        Apify returns 5 posts: 3 are new (not in DB), 2 are duplicates.
        Expected: analyze 3 new + 2 existing unanalyzed = 5 analyses total.
        """
        # Create 5 existing posts with only 3 analyses
        with Session(engine) as session:
            _create_posts_and_analyses(session, n_posts=5, n_analyses=3)

        with Session(engine) as session:
            all_posts = session.exec(select(Post)).all()
            all_analyses = session.exec(select(ProspectAnalysis)).all()
            assert len(all_posts) == 5
            assert len(all_analyses) == 3

        # Apify returns: 2 existing duplicates (tweet_0, tweet_1) + 3 new posts (tweet_5, tweet_6, tweet_7)
        apify_posts = [
            # Duplicates (already in DB)
            NormalizedPost(
                platform_post_id="tweet_0",
                author=NormalizedProfile(platform_user_id="test_user_1", username="test_user", name="Test User", followers=5000),
                text="Existing post 0",
                posted_at=datetime.now(timezone.utc),
            ),
            NormalizedPost(
                platform_post_id="tweet_1",
                author=NormalizedProfile(platform_user_id="test_user_1", username="test_user", name="Test User", followers=5000),
                text="Existing post 1",
                posted_at=datetime.now(timezone.utc),
            ),
            # New posts
            NormalizedPost(
                platform_post_id="tweet_5",
                author=NormalizedProfile(platform_user_id="test_user_1", username="test_user", name="Test User", followers=5000),
                text="New post 5 about Meta ads",
                posted_at=datetime.now(timezone.utc),
            ),
            NormalizedPost(
                platform_post_id="tweet_6",
                author=NormalizedProfile(platform_user_id="test_user_1", username="test_user", name="Test User", followers=5000),
                text="New post 6 about Meta ads",
                posted_at=datetime.now(timezone.utc),
            ),
            NormalizedPost(
                platform_post_id="tweet_7",
                author=NormalizedProfile(platform_user_id="test_user_1", username="test_user", name="Test User", followers=5000),
                text="New post 7 about Meta ads",
                posted_at=datetime.now(timezone.utc),
            ),
        ]

        scraper = MockScraper(posts=apify_posts)

        with Session(engine) as session:
            job = SearchJob(keyword="mixed test", status="PENDING")
            session.add(job)
            session.commit()
            job_id = job.id

        orchestrator = WorkflowOrchestrator(scraper=scraper, ai_pipeline=MockPipeline())
        orchestrator.process_job(job_id)

        with Session(engine) as session:
            job = session.get(SearchJob, job_id)
            all_posts = session.exec(select(Post)).all()
            all_analyses = session.exec(select(ProspectAnalysis)).all()

            assert job.status == "COMPLETED"
            # 5 existing + 3 new = 8 posts
            assert len(all_posts) == 8, f"Expected 8 posts, got {len(all_posts)}"
            # 3 existing analyses + 2 existing unanalyzed + 3 new = 8 analyses
            assert len(all_analyses) == 8, f"Expected 8 analyses, got {len(all_analyses)}"

            # Verify no duplicates
            post_ids_in_analyses = [a.post_id for a in all_analyses]
            assert len(post_ids_in_analyses) == len(set(post_ids_in_analyses))


# ============================================================
# CASE E: One LLM analysis fails → preserve clear failure state
# ============================================================
class TestCaseE:
    """CASE E: LLM fails on one post → successful analyses preserved, failure logged"""

    def setup_method(self):
        setup_db()

    def test_case_e_partial_llm_failure(self):
        """
        Apify returns 5 posts. LLM fails on post_2.
        Expected: 4 analyses created, 1 post without analysis, job COMPLETED.
        Existing analyses should not be duplicated.
        """
        apify_posts = _make_normalized_posts(5)
        scraper = MockScraper(posts=apify_posts)

        # Pipeline fails on tweet_2
        pipeline = FlakyPipeline(fail_on_ids=["tweet_2"])

        with Session(engine) as session:
            job = SearchJob(keyword="flaky test", status="PENDING")
            session.add(job)
            session.commit()
            job_id = job.id

        orchestrator = WorkflowOrchestrator(scraper=scraper, ai_pipeline=pipeline)
        orchestrator.process_job(job_id)

        with Session(engine) as session:
            job = session.get(SearchJob, job_id)
            posts = session.exec(select(Post)).all()
            analyses = session.exec(select(ProspectAnalysis)).all()

            assert job.status == "COMPLETED"
            assert len(posts) == 5
            # 4 successful + 0 filtered = 4 analyses (tweet_2 failed)
            assert len(analyses) == 4

            # Verify tweet_2 has no analysis
            analyzed_post_ids = {a.post_id for a in analyses}
            tweet_2 = session.exec(select(Post).where(Post.platform_post_id == "tweet_2")).first()
            assert tweet_2.id not in analyzed_post_ids, "tweet_2 should NOT have an analysis"

    def test_case_e_retry_after_partial_failure(self):
        """
        First run: 5 posts, LLM fails on tweet_2 → 4 analyses.
        Second run (retry): Apify returns same 5 posts → should analyze tweet_2.
        Final: 5 posts, 5 analyses.
        """
        apify_posts = _make_normalized_posts(5)
        scraper = MockScraper(posts=apify_posts)

        # First run: fails on tweet_2
        pipeline_fail = FlakyPipeline(fail_on_ids=["tweet_2"])

        with Session(engine) as session:
            job = SearchJob(keyword="retry after failure", status="PENDING")
            session.add(job)
            session.commit()
            job_id = job.id

        orchestrator1 = WorkflowOrchestrator(scraper=scraper, ai_pipeline=pipeline_fail)
        orchestrator1.process_job(job_id)

        with Session(engine) as session:
            job = session.get(SearchJob, job_id)
            assert job.status == "COMPLETED"
            analyses = session.exec(select(ProspectAnalysis)).all()
            assert len(analyses) == 4

        # Second run: now the pipeline works for all posts
        # But we need a new PENDING job (since the first one is already COMPLETED)
        pipeline_ok = MockPipeline()
        scraper2 = MockScraper(posts=_make_normalized_posts(5))

        with Session(engine) as session:
            job2 = SearchJob(keyword="retry after failure", status="PENDING")
            session.add(job2)
            session.commit()
            job2_id = job2.id

        orchestrator2 = WorkflowOrchestrator(scraper=scraper2, ai_pipeline=pipeline_ok)
        orchestrator2.process_job(job2_id)

        with Session(engine) as session:
            # The first job should have 4 analyses (tweet_2 failed)
            first_job = session.get(SearchJob, job_id)
            assert first_job.status == "COMPLETED"

            # The second job should analyze tweet_2 (existing unanalyzed)
            second_job = session.get(SearchJob, job2_id)
            assert second_job.status == "COMPLETED"

            posts = session.exec(select(Post)).all()
            analyses = session.exec(select(ProspectAnalysis)).all()

            # Still 5 posts (no duplicates)
            assert len(posts) == 5
            # Now 5 analyses (4 from first run + 1 new for tweet_2)
            assert len(analyses) == 5


# ============================================================
# EDGE CASE: Scraper fails mid-retry
# ============================================================
class TestCaseScraperFailure:
    """Scraper failure during retry should mark job as FAILED."""

    def setup_method(self):
        setup_db()

    def test_scraper_failure_with_existing_unanalyzed_posts(self):
        """10 posts exist with 7 analyses, but scraper fails → FAILED."""
        with Session(engine) as session:
            _create_posts_and_analyses(session, n_posts=10, n_analyses=7)

        class FailingScraper:
            def search_posts(self, query, limit=100):
                raise ScraperError("Connection timeout")
            def fetch_profile(self, username):
                return None

        with Session(engine) as session:
            job = SearchJob(keyword="scraper fail retry", status="PENDING")
            session.add(job)
            session.commit()
            job_id = job.id

        orchestrator = WorkflowOrchestrator(scraper=FailingScraper(), ai_pipeline=MockPipeline())
        orchestrator.process_job(job_id)

        with Session(engine) as session:
            job = session.get(SearchJob, job_id)
            assert job.status == "FAILED"
            assert "Connection timeout" in (job.error_message or "")


# ============================================================
# EDGE CASE: All posts fail validation on retry
# ============================================================
class TestCaseAllValidationFail:
    """All existing unanalyzed posts fail validation on retry."""

    def setup_method(self):
        setup_db()

    def test_all_unanalyzed_posts_fail_validation(self):
        """
        5 posts in DB with 3 analyses. The 2 unanalyzed posts have empty text.
        Apify returns 0 new posts.
        → The 2 existing unanalyzed posts fail validation → 0 analyzable → COMPLETED.
        """
        with Session(engine) as session:
            profile = SocialProfile(
                platform_user_id="val_user", username="val_user", name="Val User", followers=1000
            )
            session.add(profile)
            session.commit()
            session.refresh(profile)

            posts = []
            for i in range(5):
                text = f"Valid post {i}" if i < 3 else ""  # posts 3,4 have empty text
                post = Post(
                    platform_post_id=f"val_post_{i}",
                    profile_id=profile.id,
                    text=text,
                    posted_at=datetime.now(timezone.utc),
                )
                session.add(post)
                session.commit()
                session.refresh(post)
                posts.append(post)

            # Create analyses for first 3
            for i in range(3):
                pa = ProspectAnalysis(
                    post_id=posts[i].id,
                    profile_id=profile.id,
                    pain_category="ROAS Decline",
                    pain_evidence=f"Analysis {i}",
                    intent_level="HIGH",
                    company_fit="MEDIUM",
                    spotnxt_fit="HIGH",
                    total_score=75,
                    score_breakdown="{}",
                    reasoning=f"Reasoning {i}",
                )
                session.add(pa)
            session.commit()

        scraper = MockScraper(posts=[])  # Apify returns nothing

        with Session(engine) as session:
            job = SearchJob(keyword="validation fail test", status="PENDING")
            session.add(job)
            session.commit()
            job_id = job.id

        orchestrator = WorkflowOrchestrator(scraper=scraper, ai_pipeline=MockPipeline())
        orchestrator.process_job(job_id)

        with Session(engine) as session:
            job = session.get(SearchJob, job_id)
            # The 2 unanalyzed posts exist but fail validation (empty text)
            # So we have 2 posts to process, but both fail validation
            # → analyzed_count = 0 but posts exist → COMPLETED (skipped, not failed)
            assert job.status == "COMPLETED"
            analyses = session.exec(select(ProspectAnalysis)).all()
            assert len(analyses) == 3  # unchanged from before


# ============================================================
# THE KEY SCENARIO: Full 10-post / 7-analysis / retry demonstration
# ============================================================
class TestKeyScenario:
    """
    THE MOST IMPORTANT TEST CLASS.
    
    Demonstrates the exact scenario described in the requirements:
    10 Posts → 7 Analyses → interrupted → retry → 10 Analyses → COMPLETED.
    """

    def setup_method(self):
        setup_db()

    def test_full_10_post_7_analysis_retry_to_completion(self):
        """
        Complete demonstration of the resume scenario:

        Step 1: Create 10 Posts, 7 ProspectAnalysis records (simulating interrupted job)
        Step 2: Run job again with Apify returning same 10 tweets (all duplicates)
        Step 3: Verify:
            - No duplicate Posts created
            - No duplicate ProspectAnalysis records
            - 3 missing analyses generated
            - Final Posts = 10
            - Final Analyses = 10
            - Unanalyzed = 0
            - Job status = COMPLETED
        """
        # === STEP 1: Simulate interrupted state ===
        with Session(engine) as session:
            profile, posts, analyzed_posts = _create_posts_and_analyses(
                session, n_posts=10, n_analyses=7
            )

        # Verify preconditions
        with Session(engine) as session:
            all_posts = session.exec(select(Post)).all()
            all_analyses = session.exec(select(ProspectAnalysis)).all()

            assert len(all_posts) == 10, "Precondition: 10 posts"
            assert len(all_analyses) == 7, "Precondition: 7 analyses"

            analyzed_ids = {a.post_id for a in all_analyses}
            unanalyzed = [p for p in all_posts if p.id not in analyzed_ids]
            assert len(unanalyzed) == 3, "Precondition: 3 unanalyzed posts"

            # Record the unanalyzed post IDs for later verification
            unanalyzed_ids = {p.id for p in unanalyzed}

        # === STEP 2: Run job with Apify returning same 10 tweets ===
        scraper = MockScraper(posts=_make_normalized_posts(10))

        with Session(engine) as session:
            job = SearchJob(keyword="key scenario test", status="PENDING")
            session.add(job)
            session.commit()
            job_id = job.id

        orchestrator = WorkflowOrchestrator(scraper=scraper, ai_pipeline=MockPipeline())
        orchestrator.process_job(job_id)

        # === STEP 3: Verify final state ===
        with Session(engine) as session:
            job = session.get(SearchJob, job_id)

            # 3a. Job status = COMPLETED
            assert job.status == "COMPLETED", f"Expected COMPLETED, got {job.status}"

            all_posts = session.exec(select(Post)).all()
            all_analyses = session.exec(select(ProspectAnalysis)).all()

            # 3b. Final Posts = 10 (no duplicates)
            assert len(all_posts) == 10, f"Expected 10 posts, got {len(all_posts)}"

            # 3c. Final Analyses = 10 (7 existing + 3 new)
            assert len(all_analyses) == 10, f"Expected 10 analyses, got {len(all_analyses)}"

            # 3d. No duplicate ProspectAnalysis records
            post_ids_in_analyses = [a.post_id for a in all_analyses]
            assert len(post_ids_in_analyses) == len(set(post_ids_in_analyses)), \
                "FAIL: Duplicate ProspectAnalysis records detected!"

            # 3e. Unanalyzed = 0
            analyzed_ids_final = {a.post_id for a in all_analyses}
            unanalyzed_final = [p for p in all_posts if p.id not in analyzed_ids_final]
            assert len(unanalyzed_final) == 0, f"Expected 0 unanalyzed, got {len(unanalyzed_final)}"

            # 3f. The 3 newly analyzed posts are the ones that were previously unanalyzed
            new_analyses = [a for a in all_analyses if a.post_id in unanalyzed_ids]
            assert len(new_analyses) == 3, f"Expected 3 new analyses for previously unanalyzed posts, got {len(new_analyses)}"

            # 3g. All analyses have valid scores
            for a in all_analyses:
                assert a.total_score >= 0, f"Analysis {a.id} has invalid score: {a.total_score}"
                assert a.pain_category, f"Analysis {a.id} missing pain_category"
                assert a.intent_level, f"Analysis {a.id} missing intent_level"

            logger.info(
                f"KEY SCENARIO PASSED: {len(all_posts)} posts, "
                f"{len(all_analyses)} analyses, 0 unanalyzed, "
                f"status={job.status}"
            )


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
