from datetime import datetime, timezone
import logging
import json
from sqlmodel import Session, select
from core.database import engine
from scrapers.apify_provider import ApifyXScraper
from scrapers.reddit_apify import ApifyRedditScraper
from scrapers.exceptions import ScraperError
from core.config import settings
from core.ingestion import IngestionService
from ai.pipeline import AIPipeline
from ai.prefilter import validate_post
from models.prospect import SearchJob, Post, ProspectAnalysis

logger = logging.getLogger(__name__)

class WorkflowOrchestrator:
    def __init__(self, scraper=None, ai_pipeline=None, source: str = "x"):
        self.source = source
        self._custom_scraper = scraper is not None  # Remember if caller provided a scraper
        if scraper:
            self.scraper = scraper
        elif source == "reddit":
            self.scraper = ApifyRedditScraper(
                api_token=settings.apify_api_token,
                actor_id=settings.apify_reddit_actor_id,
            )
        else:
            self.scraper = ApifyXScraper(
                api_token=settings.apify_api_token,
                actor_id=settings.apify_actor_id,
            )
        self.ingestion = IngestionService(self.scraper, source=source)
        self.ai_pipeline = ai_pipeline or AIPipeline()

    def process_job(self, job_id: int):
        with Session(engine) as session:
            job = session.get(SearchJob, job_id)
            if not job:
                logger.error(f"Job {job_id} not found.")
                return
            
            if job.status != "PENDING":
                logger.warning(f"Job {job_id} is not PENDING. Status: {job.status}")
                return
            
            # Determine source from job or use default
            job_source = getattr(job, 'source', 'x') or 'x'
            self.source = job_source
            
            # Only create real scrapers if no custom (mock) scraper was provided
            if not self._custom_scraper:
                if job_source == "reddit":
                    self.scraper = ApifyRedditScraper(
                        api_token=settings.apify_api_token,
                        actor_id=settings.apify_reddit_actor_id,
                    )
                else:
                    self.scraper = ApifyXScraper(
                        api_token=settings.apify_api_token,
                        actor_id=settings.apify_actor_id,
                    )
            self.ingestion = IngestionService(self.scraper, source=job_source)
            
            logger.info(f"JOB START: Job {job_id} for query '{job.keyword}' (source={job_source})")
            job.status = "RUNNING"
            session.add(job)
            session.commit()
            
            try:
                # 1. FETCHING
                job.status = "FETCHING"
                session.add(job)
                session.commit()
                logger.info(f"APIFY FETCH: Searching {job_source.upper()} for '{job.keyword}'")
                
                # Use higher limit for Reddit since individual posts/comments are smaller
                fetch_limit = 30 if job_source == "reddit" else 10
                new_posts = self.ingestion.run_ingestion(query=job.keyword, session=session, limit=fetch_limit)
                job.posts_fetched += len(new_posts)
                logger.info(f"POSTS RECEIVED: {len(new_posts)} new posts ingested for job {job_id}")
                
                # 2. Find all posts that need analysis
                # This includes both newly ingested posts AND existing posts from previous
                # interrupted runs that still lack ProspectAnalysis records.
                all_posts_to_analyze = list(new_posts)  # start with newly ingested
                
                # Query for existing posts without analysis (resume/retry scenario)
                # Only look at posts from the same source as this job
                existing_unanalyzed = session.exec(
                    select(Post).outerjoin(ProspectAnalysis).where(
                        ProspectAnalysis.id == None
                    ).where(Post.source == job_source)
                ).all()
                
                for post in existing_unanalyzed:
                    if post.id not in [p.id for p in all_posts_to_analyze]:
                        all_posts_to_analyze.append(post)
                
                if existing_unanalyzed:
                    logger.info(
                        f"RESUME: Found {len(existing_unanalyzed)} existing posts without analysis "
                        f"from previous interrupted runs"
                    )
                
                # CASE A / CASE B: Nothing left to analyze
                if len(all_posts_to_analyze) == 0:
                    # Check if any posts exist at all in the DB
                    any_posts_exist = session.exec(select(Post).limit(1)).first() is not None
                    if any_posts_exist:
                        # CASE B: Posts exist but all are already analyzed → COMPLETED idempotently
                        job.status = "COMPLETED"
                        job.completed_at = datetime.now(timezone.utc)
                        session.add(job)
                        session.commit()
                        logger.info(f"JOB COMPLETED (IDEMPOTENT): Job {job_id}: all posts already analyzed, nothing new to process.")
                        return
                    else:
                        # CASE A: No posts in DB at all → FAILED
                        job.status = "FAILED"
                        job.error_message = "No posts found: no new posts from scraper and no existing posts in database."
                        job.completed_at = datetime.now(timezone.utc)
                        session.add(job)
                        session.commit()
                        logger.error(f"JOB FAILED: Job {job_id}: 0 posts total. No new posts and no existing posts in database.")
                        return
                
                # 3. ANALYZING
                job.status = "ANALYZING"
                session.add(job)
                session.commit()
                logger.info(f"ANALYSIS: Starting AI analysis for {len(all_posts_to_analyze)} posts ({len(new_posts)} new + {len(existing_unanalyzed)} existing unanalyzed)")
                
                analyzed_count = 0
                skipped_count = 0
                failed_count = 0
                
                for post in all_posts_to_analyze:
                    try:
                        # CASE B: Skip posts that already have analysis (idempotency)
                        existing_analysis = session.exec(
                            select(ProspectAnalysis).where(ProspectAnalysis.post_id == post.id)
                        ).first()
                        if existing_analysis:
                            logger.debug(f"SKIP ALREADY ANALYZED: Post {post.platform_post_id} (analysis exists)")
                            skipped_count += 1
                            continue
                        
                        # Validation check before LLM
                        is_valid, rejection_reason = validate_post(post)
                        if not is_valid:
                            logger.info(f"VALIDATION SKIP: Post {post.platform_post_id}: {rejection_reason}")
                            # Store as unanalyzed - no ProspectAnalysis record created
                            skipped_count += 1
                            continue
                        
                        logger.info(f"ANALYZING: Post {post.platform_post_id} by @{post.profile.username}")
                        
                        analysis_result = self.ai_pipeline.analyze_post(post)
                        
                        if analysis_result["status"] == "error":
                            logger.error(f"AI FAILED: Post {post.platform_post_id}: LLM error")
                            failed_count += 1
                            continue
                        
                        if analysis_result["status"] == "rejected_by_prefilter":
                            # Store the prefilter rejection so it shows up in API
                            pa = ProspectAnalysis(
                                post_id=post.id,
                                profile_id=post.profile_id,
                                pain_category="None",
                                pain_evidence="Excluded by pre-filter",
                                intent_level="LOW",
                                company_fit="LOW",
                                spotnxt_fit="LOW",
                                total_score=0,
                                score_breakdown=json.dumps({"disqualified": True, "reason": "pre_filter"}),
                                reasoning="Rejected by deterministic pre-filter (agency/freelancer/noise pattern detected)",
                                disqualification_reason="Excluded by deterministic pre-filter"
                            )
                            session.add(pa)
                            session.commit()
                            logger.info(f"FILTERED: Post {post.platform_post_id}: pre-filter rejection")
                            skipped_count += 1
                            continue
                        
                        if analysis_result["status"] == "success":
                            ai_result = analysis_result["ai_result"]
                            score = analysis_result["score"]
                            breakdown = analysis_result["breakdown"]
                            disq_reason = analysis_result.get("disqualification_reason")
                            
                            pa = ProspectAnalysis(
                                post_id=post.id,
                                profile_id=post.profile_id,
                                pain_category=ai_result.pain_category,
                                pain_evidence=ai_result.pain_evidence,
                                intent_level=ai_result.intent_level,
                                company_fit=ai_result.company_fit,
                                spotnxt_fit=ai_result.spotnxt_fit,
                                total_score=score,
                                score_breakdown=json.dumps(breakdown),
                                reasoning=ai_result.reasoning,
                                disqualification_reason=disq_reason
                            )
                            session.add(pa)
                            session.commit()
                            analyzed_count += 1
                            logger.info(
                                f"PERSISTED: Post {post.platform_post_id} | "
                                f"Score={score} | Pain={ai_result.pain_category} | "
                                f"Intent={ai_result.intent_level} | Fit={ai_result.spotnxt_fit}"
                            )
                    
                    except Exception as e:
                        # Individual post failure should not crash the whole job
                        logger.error(f"POST ERROR: Post {post.platform_post_id}: {e}")
                        failed_count += 1
                        continue
                
                # 4. COMPLETED
                job.status = "COMPLETED"
                job.completed_at = datetime.now(timezone.utc)
                session.add(job)
                session.commit()
                
                logger.info(
                    f"JOB COMPLETED: Job {job_id} | "
                    f"Fetched={job.posts_fetched} | "
                    f"Analyzed={analyzed_count} | "
                    f"Skipped={skipped_count} | "
                    f"Failed={failed_count}"
                )
                
            except ScraperError as e:
                logger.error(f"SCRAPER ERROR: Job {job_id}: {e}")
                job.status = "FAILED"
                job.error_message = f"Scraper error: {str(e)}"
                job.completed_at = datetime.now(timezone.utc)
                session.add(job)
                session.commit()
            except Exception as e:
                logger.error(f"JOB FAILED: Job {job_id}: {e}")
                job.status = "FAILED"
                job.error_message = f"Unexpected error: {str(e)}"
                job.completed_at = datetime.now(timezone.utc)
                session.add(job)
                session.commit()
