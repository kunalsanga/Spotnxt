import os
import logging
import threading
import time
from datetime import datetime, timezone
from sqlmodel import Session, select, SQLModel
from core.database import engine
from models.prospect import SearchJob, Post, SocialProfile, ProspectAnalysis
from core.workflow import WorkflowOrchestrator
from scrapers.exceptions import ScraperError

def print_log(msg):
    with open("validate.log", "a") as f:
        f.write(msg + "\n")
    print(msg)

# --- Mock Dependencies ---
class MockScraper:
    def __init__(self, should_fail=False):
        self.should_fail = should_fail
        
    def search_posts(self, query: str, limit: int = 100):
        if self.should_fail:
            raise ScraperError("Simulated Apify Scraper Error")
        
        from scrapers.base import NormalizedPost, NormalizedProfile
        from datetime import datetime, timezone
        
        return [
            NormalizedPost(
                platform_post_id=f"mock_post_1_{query}",
                author=NormalizedProfile(
                    platform_user_id="mock_user_1",
                    username="mockuser",
                    name="Mock User",
                    bio="I mock things",
                    location="Mock City",
                    website="https://mock.com",
                    followers=1000
                ),
                text=f"This is a mock post for {query}",
                posted_at=datetime.now(timezone.utc),
                url="https://x.com/mockuser/status/1",
                likes=20,
                replies=5,
                reposts=2,
                views=100
            )
        ]

class MockAIPipeline:
    def __init__(self, should_fail=False):
        self.should_fail = should_fail
        
    def analyze_post(self, post):
        if self.should_fail:
            return {"status": "error", "error": "Simulated AI Error"}
        
        # We need a mock object for ai_result that has the attributes
        class MockAIResult:
            pain_category = "ROAS Decline"
            pain_evidence = "Mock pain evidence"
            intent_level = "HIGH"
            company_fit = "MEDIUM"
            spotnxt_fit = "HIGH"
            reasoning = "Because it's a mock"
            disqualification_reason = None
            
        return {
            "status": "success",
            "ai_result": MockAIResult(),
            "score": 85,
            "breakdown": {"pain": 25, "intent": 20, "icp": 25, "fit": 15},
            "disqualification_reason": None
        }

def setup_db():
    SQLModel.metadata.drop_all(engine)
    SQLModel.metadata.create_all(engine)

def test_successful_flow():
    print_log("=== Testing Successful Flow ===")
    setup_db()
    with Session(engine) as session:
        job = SearchJob(keyword="test keyword", status="PENDING")
        session.add(job)
        session.commit()
        job_id = job.id
        
    orchestrator = WorkflowOrchestrator(scraper=MockScraper(), ai_pipeline=MockAIPipeline())
    orchestrator.process_job(job_id)
    
    with Session(engine) as session:
        job = session.get(SearchJob, job_id)
        assert job.status == "COMPLETED"
        assert job.posts_fetched == 1
        
        post = session.exec(select(Post)).first()
        assert post is not None
        assert post.text == "This is a mock post for test keyword"
        
        analysis = session.exec(select(ProspectAnalysis)).first()
        assert analysis is not None
        assert analysis.total_score == 85
        assert analysis.post_id == post.id
        print_log("Successful Flow Validated.")

def test_scraper_failure():
    print_log("=== Testing Scraper Failure ===")
    setup_db()
    with Session(engine) as session:
        job = SearchJob(keyword="fail scraper", status="PENDING")
        session.add(job)
        session.commit()
        job_id = job.id
        
    orchestrator = WorkflowOrchestrator(scraper=MockScraper(should_fail=True), ai_pipeline=MockAIPipeline())
    orchestrator.process_job(job_id)
    
    with Session(engine) as session:
        job = session.get(SearchJob, job_id)
        assert job.status == "FAILED"
        assert "Simulated Apify Scraper Error" in job.error_message
        print_log("Scraper Failure Validated.")

def test_ai_failure():
    print_log("=== Testing AI Failure ===")
    setup_db()
    with Session(engine) as session:
        job = SearchJob(keyword="fail ai", status="PENDING")
        session.add(job)
        session.commit()
        job_id = job.id
        
    orchestrator = WorkflowOrchestrator(scraper=MockScraper(), ai_pipeline=MockAIPipeline(should_fail=True))
    orchestrator.process_job(job_id)
    
    with Session(engine) as session:
        job = session.get(SearchJob, job_id)
        assert job.status == "COMPLETED"
        assert job.posts_fetched == 1
        
        post = session.exec(select(Post)).first()
        assert post is not None
        
        analysis = session.exec(select(ProspectAnalysis)).first()
        assert analysis is None # Ensure no false score-0 analysis
        print_log("AI Failure Validated: Post saved, no analysis.")

def test_idempotent_processing():
    print_log("=== Testing Idempotent Processing ===")
    setup_db()
    with Session(engine) as session:
        job = SearchJob(keyword="idempotent", status="PENDING")
        session.add(job)
        session.commit()
        job_id = job.id
        
    orchestrator = WorkflowOrchestrator(scraper=MockScraper(), ai_pipeline=MockAIPipeline())
    
    # Run twice
    orchestrator.process_job(job_id)
    orchestrator.process_job(job_id) # Should abort early because status != PENDING
    
    with Session(engine) as session:
        posts = session.exec(select(Post)).all()
        assert len(posts) == 1
        analyses = session.exec(select(ProspectAnalysis)).all()
        assert len(analyses) == 1
        print_log("Idempotent Processing Validated.")

def test_graceful_shutdown():
    print_log("=== Testing Graceful Worker Shutdown ===")
    from worker import schedule_repeated_jobs
    import worker
    
    def mock_sleep(seconds):
        raise KeyboardInterrupt()
        
    class MockOrchestrator:
        def process_job(self, job_id):
            print_log(f"Mock processing job {job_id}")
            with Session(engine) as session:
                job = session.get(SearchJob, job_id)
                job.status = "COMPLETED"
                session.add(job)
                session.commit()
    
    original_sleep = worker.time.sleep
    original_orchestrator = worker.WorkflowOrchestrator
    worker.time.sleep = mock_sleep
    worker.WorkflowOrchestrator = MockOrchestrator
    
    try:
        setup_db()
        with Session(engine) as session:
            jobs = session.exec(select(SearchJob)).all()
            for j in jobs:
                session.delete(j)
            session.commit()
            
        worker.run_worker()
        print_log("Graceful Shutdown Validated.")
    finally:
        worker.time.sleep = original_sleep
        worker.WorkflowOrchestrator = original_orchestrator

if __name__ == "__main__":
    try:
        test_successful_flow()
        test_scraper_failure()
        test_ai_failure()
        test_idempotent_processing()
        test_graceful_shutdown()
        print_log("ALL VALIDATIONS PASSED.")
    except Exception as e:
        print_log(f"Validation failed: {e}")
        raise
