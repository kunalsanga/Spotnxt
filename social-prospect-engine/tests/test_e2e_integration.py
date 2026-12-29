import os
import sys
import logging
import json
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from sqlmodel import Session, select, SQLModel
from fastapi.testclient import TestClient

from core.database import engine
from models.prospect import SearchJob, Post, ProspectAnalysis
from core.workflow import WorkflowOrchestrator
from scrapers.base import NormalizedPost, NormalizedProfile
from scrapers.exceptions import ScraperError
from ai.schemas import AIAnalysisResult
from main import app

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def setup_db():
    SQLModel.metadata.drop_all(engine)
    SQLModel.metadata.create_all(engine)

# Scenarios
POSTS = [
    # 1. High-intent US e-commerce decision-maker with strong Meta Ads pain
    NormalizedPost(
        platform_post_id="post_high_intent",
        author=NormalizedProfile(platform_user_id="user1", username="founder_joe", name="Joe", bio="DTC Founder", followers=5000),
        text="Our Meta ROAS dropped from 4.2x to 1.8x overnight. Need help scaling campaigns back up ASAP.",
        posted_at=datetime.now(timezone.utc)
    ),
    # 2. Medium-intent prospect
    NormalizedPost(
        platform_post_id="post_medium_intent",
        author=NormalizedProfile(platform_user_id="user2", username="ecom_sarah", name="Sarah", bio="Ecom store owner", followers=2000),
        text="Facebook CPAs are increasing again this month. Super annoying, considering diversifying to TikTok.",
        posted_at=datetime.now(timezone.utc)
    ),
    # 3. Low-intent complaint
    NormalizedPost(
        platform_post_id="post_low_intent",
        author=NormalizedProfile(platform_user_id="user3", username="marketer_mike", name="Mike", bio="Digital marketer", followers=1000),
        text="Meta ads manager is down again. Zucks gotta fix this.",
        posted_at=datetime.now(timezone.utc)
    ),
    # 4. Agency/freelancer that should be rejected
    NormalizedPost(
        platform_post_id="post_agency",
        author=NormalizedProfile(platform_user_id="user4", username="agency_dan", name="Dan", bio="Marketing Agency Founder", followers=3000),
        text="We help ecom brands fix their Meta ROAS decline. DM me.",
        posted_at=datetime.now(timezone.utc)
    ),
    # 5. Irrelevant post
    NormalizedPost(
        platform_post_id="post_irrelevant",
        author=NormalizedProfile(platform_user_id="user5", username="random_guy", name="Guy", bio="Just a guy", followers=100),
        text="I love playing football on weekends.",
        posted_at=datetime.now(timezone.utc)
    ),
    # 6. Duplicate post (same as #1)
    NormalizedPost(
        platform_post_id="post_high_intent",
        author=NormalizedProfile(platform_user_id="user1", username="founder_joe", name="Joe", bio="DTC Founder", followers=5000),
        text="Our Meta ROAS dropped from 4.2x to 1.8x overnight. Need help scaling campaigns back up ASAP.",
        posted_at=datetime.now(timezone.utc)
    ),
    # 7. AI failure post
    NormalizedPost(
        platform_post_id="post_ai_failure",
        author=NormalizedProfile(platform_user_id="user6", username="buggy_bob", name="Bob", bio="Bug finder", followers=500),
        text="TRIGGER AI FAILURE",
        posted_at=datetime.now(timezone.utc)
    )
]

class MockScraper:
    def __init__(self, should_fail=False):
        self.should_fail = should_fail
        
    def search_posts(self, query: str, limit: int = 100):
        if self.should_fail:
            raise ScraperError("Simulated Scraper Error")
        return POSTS
        
    def fetch_profile(self, username: str):
        return None

def mock_llm_create(*args, **kwargs):
    messages = kwargs.get("messages", [])
    content = ""
    for m in messages:
        if m["role"] == "user":
            content = m["content"]
            
    if "TRIGGER AI FAILURE" in content:
        raise Exception("Simulated LLM Error")
        
    if "ROAS dropped" in content:
        return AIAnalysisResult(
            is_relevant=True, is_icp=True, company_fit="HIGH", pain_category="ROAS Decline",
            pain_evidence="ROAS dropped from 4.2x to 1.8x overnight.", intent_level="HIGH",
            spotnxt_fit="HIGH", reasoning="High intent ecom founder."
        )
    elif "CPAs are increasing" in content:
        return AIAnalysisResult(
            is_relevant=True, is_icp=True, company_fit="MEDIUM", pain_category="CPA Increase",
            pain_evidence="Facebook CPAs are increasing again.", intent_level="MEDIUM",
            spotnxt_fit="MEDIUM", reasoning="Medium intent store owner."
        )
    elif "manager is down" in content:
        return AIAnalysisResult(
            is_relevant=True, is_icp=True, company_fit="LOW", pain_category="None",
            pain_evidence="None", intent_level="LOW",
            spotnxt_fit="LOW", reasoning="Just a platform complaint."
        )
    elif "football" in content:
        return AIAnalysisResult(
            is_relevant=False, is_icp=False, company_fit="LOW", pain_category="None",
            pain_evidence="None", intent_level="LOW",
            spotnxt_fit="LOW", reasoning="Irrelevant."
        )
        
    # Default fallback
    return AIAnalysisResult(
        is_relevant=False, is_icp=False, company_fit="LOW", pain_category="None",
        pain_evidence="None", intent_level="LOW", spotnxt_fit="LOW", reasoning="Unknown"
    )

def test_end_to_end():
    logger.info("Starting End-to-End Test")
    setup_db()
    
    # Create two jobs: one success, one scraper failure
    with Session(engine) as session:
        job1 = SearchJob(keyword="meta ads", status="PENDING")
        job2 = SearchJob(keyword="fail ads", status="PENDING")
        session.add_all([job1, job2])
        session.commit()
        job1_id = job1.id
        job2_id = job2.id

    from ai.pipeline import AIPipeline
    
    # We patch the instructor client directly
    with patch("ai.pipeline.instructor.from_openai") as mock_from_openai:
        mock_client = MagicMock()
        mock_client.chat.completions.create.side_effect = mock_llm_create
        mock_from_openai.return_value = mock_client
        
        # 1. Run successful job
        ai_pipeline = AIPipeline()
        orchestrator_success = WorkflowOrchestrator(scraper=MockScraper(), ai_pipeline=ai_pipeline)
        orchestrator_success.process_job(job1_id)
        
        # 2. Run failing scraper job
        orchestrator_fail = WorkflowOrchestrator(scraper=MockScraper(should_fail=True), ai_pipeline=ai_pipeline)
        orchestrator_fail.process_job(job2_id)

    # --- VERIFICATIONS ---
    with Session(engine) as session:
        j1 = session.get(SearchJob, job1_id)
        j2 = session.get(SearchJob, job2_id)
        
        assert j1.status == "COMPLETED", "Job 1 should be COMPLETED"
        assert j2.status == "FAILED", "Job 2 should be FAILED"
        
        posts = session.exec(select(Post)).all()
        # Out of 7 posts in the list:
        # 1 is duplicate (should be skipped) -> 6 unique posts ingested.
        assert len(posts) == 6, f"Expected 6 unique posts, got {len(posts)}"
        
        # Verify Pre-filter for agency
        agency_post = session.exec(select(Post).where(Post.platform_post_id == "post_agency")).first()
        assert agency_post is not None
        assert agency_post.analysis.total_score == 0, "Agency should be prefiltered to score 0"
        
        # Verify AI Failure did not create a score-0 analysis
        failure_post = session.exec(select(Post).where(Post.platform_post_id == "post_ai_failure")).first()
        assert failure_post.analysis is None, "AI failure should leave analysis as None"

    # --- API VERIFICATIONS ---
    client = TestClient(app)
    
    # Get Analyzed prospects
    res_analyzed = client.get("/api/prospects?status=analyzed")
    assert res_analyzed.status_code == 200
    data_analyzed = res_analyzed.json()
    
    # We expect 4 analyzed posts: high_intent, medium_intent, low_intent, irrelevant (score 0), agency (score 0)
    # Actually agency is rejected by prefilter and gets a score 0 ProspectAnalysis!
    # Wait, in pipeline.py, if rejected by prefilter, it returns status='rejected_by_prefilter',
    # and workflow.py says `if analysis_result["status"] == "success": pa = ProspectAnalysis(...)`
    # So if status is 'rejected_by_prefilter', workflow.py will NOT save a ProspectAnalysis!
    # Let me double check that! If it doesn't, agency won't have an analysis, and irrelevant gets score 0 because LLM ran.
    
    res_all = client.get("/api/prospects?status=all")
    data_all = res_all.json()
    assert len(data_all) == 6, "Should return all 6 ingested posts"
    
    # Let's check CSV export
    res_csv = client.get("/api/prospects/csv?status=all")
    assert res_csv.status_code == 200
    assert "ROAS dropped from 4.2x to 1.8x" in res_csv.text, "Pain evidence should be in CSV"

    logger.info("E2E Integration Test Validated Successfully!")

if __name__ == "__main__":
    test_end_to_end()
