import time
import logging
from datetime import datetime, timezone, timedelta
from sqlmodel import Session, select
from core.database import engine, create_db_and_tables
from models.prospect import SearchJob
from core.workflow import WorkflowOrchestrator

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

QUERIES = ['"Meta ads" "ROAS"']
REDDIT_QUERIES = ['"Meta ads" "ROAS"', '"Facebook ads" "ROAS"']
INTERVAL_HOURS = 12

def schedule_repeated_jobs():
    """Checks if we need to schedule new PENDING jobs based on the interval."""
    with Session(engine) as session:
        # Schedule X/Twitter jobs
        for keyword in QUERIES:
            latest_job = session.exec(
                select(SearchJob)
                .where(SearchJob.keyword == keyword)
                .where(SearchJob.source == "x")
                .where(SearchJob.status == "COMPLETED")
                .order_by(SearchJob.completed_at.desc())
            ).first()

            needs_new_job = False
            if not latest_job:
                needs_new_job = True
            elif latest_job.completed_at:
                completed_at = latest_job.completed_at
                if completed_at.tzinfo is None:
                    completed_at = completed_at.replace(tzinfo=timezone.utc)

                hours_since = (datetime.now(timezone.utc) - completed_at).total_seconds() / 3600
                if hours_since >= INTERVAL_HOURS:
                    needs_new_job = True

            if needs_new_job:
                pending_job = session.exec(
                    select(SearchJob)
                    .where(SearchJob.keyword == keyword)
                    .where(SearchJob.source == "x")
                    .where(SearchJob.status.in_(["PENDING", "RUNNING", "FETCHING", "ANALYZING"]))
                ).first()
                
                if not pending_job:
                    new_job = SearchJob(keyword=keyword, source="x", status="PENDING")
                    session.add(new_job)
                    session.commit()
                    logger.info(f"Scheduled new X job for '{keyword}'")

        # Schedule Reddit jobs
        for keyword in REDDIT_QUERIES:
            latest_job = session.exec(
                select(SearchJob)
                .where(SearchJob.keyword == keyword)
                .where(SearchJob.source == "reddit")
                .where(SearchJob.status == "COMPLETED")
                .order_by(SearchJob.completed_at.desc())
            ).first()

            needs_new_job = False
            if not latest_job:
                needs_new_job = True
            elif latest_job.completed_at:
                completed_at = latest_job.completed_at
                if completed_at.tzinfo is None:
                    completed_at = completed_at.replace(tzinfo=timezone.utc)

                hours_since = (datetime.now(timezone.utc) - completed_at).total_seconds() / 3600
                if hours_since >= INTERVAL_HOURS:
                    needs_new_job = True

            if needs_new_job:
                pending_job = session.exec(
                    select(SearchJob)
                    .where(SearchJob.keyword == keyword)
                    .where(SearchJob.source == "reddit")
                    .where(SearchJob.status.in_(["PENDING", "RUNNING", "FETCHING", "ANALYZING"]))
                ).first()
                
                if not pending_job:
                    new_job = SearchJob(keyword=keyword, source="reddit", status="PENDING")
                    session.add(new_job)
                    session.commit()
                    logger.info(f"Scheduled new Reddit job for '{keyword}'")

def run_worker():
    logger.info("Initializing database...")
    create_db_and_tables()
    
    orchestrator = WorkflowOrchestrator()
    logger.info("Worker started. Press Ctrl+C to exit.")
    
    try:
        while True:
            schedule_repeated_jobs()
            
            with Session(engine) as session:
                pending_job = session.exec(
                    select(SearchJob).where(SearchJob.status == "PENDING").order_by(SearchJob.started_at)
                ).first()
                
                if pending_job:
                    logger.info(f"Found PENDING job {pending_job.id} for '{pending_job.keyword}'")
                    job_id = pending_job.id
                else:
                    job_id = None
            
            if job_id:
                orchestrator.process_job(job_id)
            else:
                # No jobs, sleep before polling again
                time.sleep(10)
                
    except KeyboardInterrupt:
        logger.info("Graceful shutdown requested. Exiting worker loop.")

if __name__ == "__main__":
    run_worker()
