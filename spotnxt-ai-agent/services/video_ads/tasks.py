"""services/video_ads/tasks.py

Celery tasks for the video-ads pipeline.

Two tasks:
  run_draft_workflow  — Stages 1-5 (LLM, fast, cheap)
  run_render_workflow — Stages 6-11 (video gen, audio, FFmpeg, expensive)
"""

import asyncio
import logging

from services.video_ads.celery_app import celery_app

logger = logging.getLogger(__name__)


def _run_async(coro):
    """Run an async coroutine from a synchronous Celery task."""
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor() as pool:
                future = pool.submit(asyncio.run, coro)
                return future.result()
        return loop.run_until_complete(coro)
    except RuntimeError:
        return asyncio.run(coro)


# ── Task 1: Draft (Stages 1-5) ──────────────────────────────────────────────

@celery_app.task(
    bind=True,
    name="video_ads.run_draft",
    queue="video_ads",
    max_retries=2,
    default_retry_delay=30,
    autoretry_for=(Exception,),
    retry_backoff=True,
)
def run_draft_workflow(self, workflow_id: str, request_data: dict):
    """Celery task: run stages 1-5 (LLM draft generation).

    Args:
        workflow_id:  Pre-created UUID string from the API route.
        request_data: The raw request payload dict.
    """
    logger.info("[Celery] Starting draft workflow: %s", workflow_id)
    try:
        from services.video_ads.orchestrator import generate_draft
        _run_async(generate_draft(request_data, workflow_id=workflow_id))
        logger.info("[Celery] Draft %s complete — awaiting user approval.", workflow_id)
    except Exception as exc:
        logger.error("[Celery] Draft %s failed: %s", workflow_id, exc)
        raise self.retry(exc=exc)


# ── Task 2: Render (Stages 6-11) ────────────────────────────────────────────

@celery_app.task(
    bind=True,
    name="video_ads.run_render",
    queue="video_ads",
    max_retries=3,
    default_retry_delay=60,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=300,
    # Give enough time for Veo + FFmpeg (max 15 minutes)
    time_limit=900,
    soft_time_limit=840,
)
def run_render_workflow(self, workflow_id: str, approved_data: dict | None = None):
    """Celery task: run stages 6-11 (video generation + render).

    Args:
        workflow_id:   UUID of a DRAFT_READY job.
        approved_data: User-edited script/storyboard/avatars (or None).
    """
    logger.info("[Celery] Starting render workflow: %s", workflow_id)
    try:
        from services.video_ads.orchestrator import render_video
        _run_async(render_video(workflow_id, approved_data=approved_data))
        logger.info("[Celery] Render %s complete.", workflow_id)
    except Exception as exc:
        logger.error("[Celery] Render %s failed: %s", workflow_id, exc)
        raise self.retry(exc=exc)


# ── Legacy Task: Full pipeline (kept for backward compatibility) ─────────────

@celery_app.task(
    bind=True,
    name="video_ads.run_workflow",
    queue="video_ads",
    max_retries=3,
    default_retry_delay=60,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=300,
)
def run_video_ad_workflow(self, workflow_id: str, request_data: dict):
    """Celery task: run full 11-stage pipeline without human review pause."""
    logger.info("[Celery] Starting full workflow: %s", workflow_id)
    try:
        from services.video_ads.orchestrator import start_video_ads_workflow
        _run_async(start_video_ads_workflow(request_data, workflow_id=workflow_id))
        logger.info("[Celery] Full workflow %s completed.", workflow_id)
    except Exception as exc:
        logger.error("[Celery] Full workflow %s failed: %s", workflow_id, exc)
        raise self.retry(exc=exc)
