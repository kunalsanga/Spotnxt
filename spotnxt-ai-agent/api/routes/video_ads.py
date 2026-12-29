"""api/routes/video_ads.py

FastAPI routes for the AI video-ads generation pipeline.

Endpoints:
  POST /video-ads/draft              → Phase 1: Generate script + storyboard (fast, cheap)
  GET  /video-ads/{id}               → Poll DB for workflow status + all stage outputs
  PUT  /video-ads/{id}/approve       → Phase 2: User approves (+ optional edits), trigger render
  GET  /video-ads/{id}/task          → Poll Celery task state

  POST /video-ads (legacy)           → Full 11-stage pipeline in one shot
"""

import uuid
import logging
from typing import Optional, List

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from db.session import get_async_db
from models.video_ad_job import VideoAdJob

router = APIRouter()
logger = logging.getLogger(__name__)


# ── Request / Response schemas ─────────────────────────────────────────────────

class VideoAdRequest(BaseModel):
    title: str
    brief: str
    audience: dict = {}
    language: Optional[str] = None  # e.g. "tamil", "hindi", "telugu" — auto-detected if not set


class SceneEdit(BaseModel):
    """A single editable storyboard scene."""
    scene: int
    segment: Optional[str] = None
    description: Optional[str] = None
    supertext: Optional[str] = None
    action: Optional[str] = None


class ApproveRequest(BaseModel):
    """Payload for the /approve endpoint.

    All fields are optional — the user edits only what they want to change.
    Any field left as None retains the AI-generated value from the draft.
    """
    script: Optional[str] = None
    storyboard: Optional[List[SceneEdit]] = None
    avatar_profiles: Optional[List[dict]] = None


class VideoAdStatusResponse(BaseModel):
    workflow_id: str
    status: str
    creative_brief: Optional[str] = None
    script: Optional[str] = None
    storyboard: Optional[list] = None
    avatar_profiles: Optional[list] = None
    camera_plan: Optional[list] = None
    keyframe_urls: Optional[list] = None
    clip_urls: Optional[list] = None
    audio_url: Optional[str] = None
    review_result: Optional[dict] = None
    final_video_url: Optional[str] = None
    error_message: Optional[str] = None


# ── PHASE 1: Generate Draft ────────────────────────────────────────────────────

@router.post(
    "/video-ads/draft",
    summary="Phase 1 — Generate AI script + storyboard (no video yet)",
    tags=["Video Ads"],
    response_model=dict,
    status_code=202,
)
async def generate_draft(
    request: VideoAdRequest,
    db: AsyncSession = Depends(get_async_db),
):
    """Run stages 1-5 (LLM only) and pause for user review.

    Returns immediately with a ``workflow_id``.
    Poll ``GET /video-ads/{workflow_id}`` until status = ``DRAFT_READY``.
    The response will contain the editable ``script``, ``storyboard``,
    and ``avatar_profiles`` the user can modify before approving.
    """
    from services.video_ads.tasks import run_draft_workflow

    workflow_id = str(uuid.uuid4())

    # Pre-create DB row so polling finds it immediately
    job = VideoAdJob(
        id=uuid.UUID(workflow_id),
        status="PENDING",
        request_payload=request.model_dump(),
    )
    db.add(job)
    await db.commit()

    # Dispatch to Celery (non-blocking — LLM stages only)
    celery_task = run_draft_workflow.apply_async(
        args=[workflow_id, request.model_dump()],
        queue="video_ads",
    )

    logger.info("[API] Draft workflow %s queued (task %s)", workflow_id, celery_task.id)
    return {
        "workflow_id": workflow_id,
        "task_id":     celery_task.id,
        "status":      "queued",
        "message":     "Draft generation started. Poll GET /video-ads/{workflow_id} until status = DRAFT_READY, then call PUT /video-ads/{workflow_id}/approve to render.",
    }


# ── PHASE 2: Approve + Render ──────────────────────────────────────────────────

@router.put(
    "/video-ads/{workflow_id}/approve",
    summary="Phase 2 — Approve (+ edit) draft and trigger video render",
    tags=["Video Ads"],
    response_model=dict,
    status_code=202,
)
async def approve_and_render(
    workflow_id: str,
    request: ApproveRequest,
    db: AsyncSession = Depends(get_async_db),
):
    """Accept the user-approved (optionally edited) draft and begin video rendering.

    The user can pass back:
      - ``script``          — edited voiceover text
      - ``storyboard``      — edited scene list (description, action, supertext)
      - ``avatar_profiles`` — different avatar selection

    Any field left as ``null`` / not provided uses the original AI-generated value.

    Triggers Celery to run stages 6-11 (video gen, audio, FFmpeg render).
    Returns immediately. Poll ``GET /video-ads/{workflow_id}`` until
    status = ``COMPLETED``.
    """
    from services.video_ads.tasks import run_render_workflow

    # Validate workflow exists and is in DRAFT_READY state
    try:
        parsed_id = uuid.UUID(workflow_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid workflow_id format.")

    result = await db.execute(select(VideoAdJob).where(VideoAdJob.id == parsed_id))
    job: VideoAdJob | None = result.scalars().first()

    if not job:
        raise HTTPException(status_code=404, detail="Workflow not found.")
    if job.status not in ("DRAFT_READY", "RENDER_FAILED"):
        raise HTTPException(
            status_code=409,
            detail=f"Workflow is not ready to render. Current status: '{job.status}'. "
                   "Wait for status = 'DRAFT_READY' before approving.",
        )

    # Serialize user edits (convert Pydantic models to plain dicts)
    approved_data = {}
    if request.script is not None:
        approved_data["script"] = request.script
    if request.storyboard is not None:
        approved_data["storyboard"] = [s.model_dump() for s in request.storyboard]
    if request.avatar_profiles is not None:
        approved_data["avatar_profiles"] = request.avatar_profiles

    # Mark as queued for render
    job.status = "PENDING_RENDER"
    await db.commit()

    # Dispatch render task to Celery
    celery_task = run_render_workflow.apply_async(
        args=[workflow_id, approved_data or None],
        queue="video_ads",
    )

    logger.info("[API] Render workflow %s queued (task %s)", workflow_id, celery_task.id)
    return {
        "workflow_id": workflow_id,
        "task_id":     celery_task.id,
        "status":      "render_queued",
        "edits_applied": list(approved_data.keys()),
        "message":     "Video render started. Poll GET /video-ads/{workflow_id} until status = COMPLETED.",
    }


# ── Status Polling ─────────────────────────────────────────────────────────────

@router.get(
    "/video-ads/{workflow_id}",
    summary="Poll pipeline status (works for both draft and render phases)",
    tags=["Video Ads"],
    response_model=VideoAdStatusResponse,
)
async def get_video_ad_status(
    workflow_id: str,
    db: AsyncSession = Depends(get_async_db),
):
    """Return the current DB status and all available stage outputs.

    Status values:
      PENDING          → Job created, worker not started yet
      DRAFT_RUNNING    → Stages 1-5 running
      DRAFT_READY      → Draft complete — user can review and edit
      PENDING_RENDER   → User approved, waiting for Celery worker
      RENDER_RUNNING   → Stages 6-11 running
      CLIPS_READY      → Video clips generated, audio/review in progress
      COMPLETED        → Final MP4 ready (see final_video_url)
      REVIEW_FAILED    → Ad quality check failed (see error_message)
      RENDER_FAILED    → Render crashed (can retry via /approve)
      FAILED           → Draft generation crashed
    """
    try:
        parsed_id = uuid.UUID(workflow_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid workflow_id format.")

    result = await db.execute(select(VideoAdJob).where(VideoAdJob.id == parsed_id))
    job: VideoAdJob | None = result.scalars().first()

    if not job:
        raise HTTPException(status_code=404, detail="Workflow not found.")

    return VideoAdStatusResponse(
        workflow_id=str(job.id),
        status=job.status,
        creative_brief=job.creative_brief,
        script=job.script,
        storyboard=job.storyboard,
        avatar_profiles=job.avatar_profiles,
        camera_plan=getattr(job, "camera_plan", None),
        keyframe_urls=job.keyframe_urls,
        clip_urls=job.clip_urls,
        audio_url=job.audio_url,
        review_result=job.review_result,
        final_video_url=job.final_video_url,
        error_message=job.error_message,
    )


from services.video_ads.engines.s3_upload import generate_presigned_url

@router.get(
    "/video-ads/{workflow_id}/stream",
    summary="Get a temporary public URL for the final video (for Frontend <video> tags)",
    tags=["Video Ads"],
)
async def get_video_stream_url(
    workflow_id: str,
    db: AsyncSession = Depends(get_async_db),
):
    """Returns a presigned S3 URL valid for 1 hour so the frontend can play the private video."""
    try:
        parsed_id = uuid.UUID(workflow_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid workflow_id format.")

    result = await db.execute(select(VideoAdJob).where(VideoAdJob.id == parsed_id))
    job: VideoAdJob | None = result.scalars().first()

    if not job or not job.final_video_url:
        raise HTTPException(status_code=404, detail="Video not found or not finished rendering.")

    try:
        presigned_url = generate_presigned_url(job.final_video_url)
        return {"presigned_url": presigned_url}
    except Exception as e:
        logger.error(f"Failed to generate presigned URL: {e}")
        raise HTTPException(status_code=500, detail="Failed to generate secure streaming link.")


# ── Celery Task State ──────────────────────────────────────────────────────────

@router.get(
    "/video-ads/{workflow_id}/task",
    summary="Poll raw Celery task state",
    tags=["Video Ads"],
    response_model=dict,
)
async def get_celery_task_state(workflow_id: str):
    """Check the raw Celery task state. Returns: PENDING | STARTED | SUCCESS | FAILURE | RETRY."""
    from services.video_ads.celery_app import celery_app
    from celery.result import AsyncResult

    task = AsyncResult(workflow_id, app=celery_app)
    return {
        "workflow_id":  workflow_id,
        "celery_state": task.state,
        "celery_info":  str(task.info) if task.info else None,
    }


# ── Legacy: Full pipeline in one shot ─────────────────────────────────────────

@router.post(
    "/video-ads",
    summary="[Legacy] Full 11-stage pipeline (no human review pause)",
    tags=["Video Ads"],
    response_model=dict,
    status_code=202,
)
async def generate_video_ad(
    request: VideoAdRequest,
    db: AsyncSession = Depends(get_async_db),
):
    """Enqueue the full multi-agent pipeline (no draft review step).
    For the two-phase flow use POST /video-ads/draft instead.
    """
    from services.video_ads.tasks import run_video_ad_workflow

    workflow_id = str(uuid.uuid4())
    job = VideoAdJob(
        id=uuid.UUID(workflow_id),
        status="PENDING",
        request_payload=request.model_dump(),
    )
    db.add(job)
    await db.commit()

    celery_task = run_video_ad_workflow.apply_async(
        args=[workflow_id, request.model_dump()],
        queue="video_ads",
    )

    logger.info("[API] Full workflow %s queued (task %s)", workflow_id, celery_task.id)
    return {
        "workflow_id": workflow_id,
        "task_id":     celery_task.id,
        "status":      "queued",
    }
