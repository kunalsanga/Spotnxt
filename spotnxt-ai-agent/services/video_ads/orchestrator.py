"""services/video_ads/orchestrator.py

Central orchestration layer — split into two callable phases:

  Phase 1 — generate_draft (Stages 1–5, fast & cheap LLM only)
    1. Creative Director  → creative brief
    2. Script Writer      → marketing script
    3. Storyboard Planner → scene list
    4. Avatar Casting     → avatar profiles
    5. Cinematography     → camera / lens / lighting plan

  Phase 2 — render_video (Stages 6–11, heavy & expensive)
    6.  Image Generation  → keyframe images (S3 URLs)
    7.  Video Generation  → motion clips   (S3 URLs)
    8.  Continuity Check  → validates clip-to-clip consistency
    9.  Audio Engine      → voice-over + music track
    10. Ad Reviewer       → quality + compliance gate
    11. Final Render      → FFmpeg stitch → final MP4 (S3 URL)

Status flow:
  PENDING → DRAFT_RUNNING → DRAFT_READY → RENDER_RUNNING
  → CLIPS_READY → COMPLETED | REVIEW_FAILED | FAILED
"""

import uuid
import logging
from typing import Dict

from sqlalchemy.future import select

from db.session import AsyncSessionLocal
from models.video_ad_job import VideoAdJob

# ── Agents ──────────────────────────────────────────────────────────────────
from services.video_ads.agents.creative_director import CreativeDirectorAgent
from services.video_ads.agents.script_writer import ScriptWriterAgent
from services.video_ads.agents.storyboard_planner import StoryboardPlannerAgent
from services.video_ads.agents.avatar_casting import AvatarCastingAgent
from services.video_ads.agents.reviewer import AdReviewerAgent

# ── Engines ─────────────────────────────────────────────────────────────────
from services.video_ads.engines.cinematography import CinematographyEngine
from services.video_ads.engines.image_gen import ImageGenerationEngine
from services.video_ads.engines.video_gen import VideoGenerationEngine
from services.video_ads.engines.continuity import ContinuityEngine
from services.video_ads.engines.audio import AudioEngine

# ── Render ──────────────────────────────────────────────────────────────────
from services.video_ads.render import FinalRenderService

logger = logging.getLogger(__name__)


# ============================================================================
# PHASE 1 — DRAFT (Stages 1–5)
# ============================================================================

async def generate_draft(request_data: Dict, workflow_id: str | None = None) -> str:
    """Run the cheap LLM-only stages and pause for user review.

    Stages run: Creative Director → Script → Storyboard → Avatar → Cinematography.
    Status is set to DRAFT_READY on success so the frontend can present the
    editable output to the user.

    Args:
        request_data: The raw API request payload.
        workflow_id:  Optional pre-created UUID string from the route.
    Returns:
        ``workflow_id`` (str UUID) the client can use to fetch the draft.
    """
    wf_id = uuid.UUID(workflow_id) if workflow_id else uuid.uuid4()
    logger.info("[%s] Phase 1 – Generating draft (Stages 1-5)", wf_id)

    async with AsyncSessionLocal() as db:
        async with db.begin():
            # Upsert DB record
            result = await db.execute(select(VideoAdJob).where(VideoAdJob.id == wf_id))
            job: VideoAdJob | None = result.scalars().first()
            if job is None:
                job = VideoAdJob(id=wf_id, request_payload=request_data)
                db.add(job)
                await db.flush()

            job.status = "DRAFT_RUNNING"

            try:
                # ── Stage 1: Creative Director ─────────────────────────────
                logger.info("[%s] Stage 1 – Creative Director", wf_id)
                creative_brief = await CreativeDirectorAgent.generate_brief(request_data)
                job.creative_brief = creative_brief

                # ── Detect target language from brief ──────────────────────
                from services.video_ads.agents.script_writer import detect_language
                language = detect_language(creative_brief)
                logger.info("[%s] Detected language: %s", wf_id, language)

                # ── Stage 2: Script Writer ─────────────────────────────────
                logger.info("[%s] Stage 2 – Script Writer", wf_id)
                script = await ScriptWriterAgent.write_script(creative_brief, language=language)
                job.script = script

                # ── Stage 3: Storyboard Planner ───────────────────────────
                logger.info("[%s] Stage 3 – Storyboard Planner", wf_id)
                storyboard = await StoryboardPlannerAgent.plan_storyboard(script)
                job.storyboard = storyboard

                # ── Stage 4: Avatar Casting ────────────────────────────────
                logger.info("[%s] Stage 4 – Avatar Casting", wf_id)
                audience = request_data.get("audience", {})
                avatars = await AvatarCastingAgent.select_avatars(audience)
                job.avatar_profiles = avatars

                # ── Stage 5: Cinematography ────────────────────────────────
                logger.info("[%s] Stage 5 – Cinematography", wf_id)
                camera_plan = await CinematographyEngine.plan(storyboard)
                job.camera_plan = camera_plan

                # PAUSE HERE — mark as ready for user review
                job.status = "DRAFT_READY"
                logger.info("[%s] Draft ready — awaiting user approval.", wf_id)

            except Exception as exc:
                logger.exception("[%s] Draft generation failed: %s", wf_id, exc)
                job.status = "FAILED"
                job.error_message = str(exc)

    return str(wf_id)


# ============================================================================
# PHASE 2 — RENDER (Stages 6–11)
# ============================================================================

async def render_video(workflow_id: str, approved_data: Dict | None = None) -> str:
    """Run the expensive video-generation stages using approved/edited draft.

    Picks up the draft from the DB. If ``approved_data`` is provided, the
    user's edited script, storyboard, and avatars are merged in before
    rendering so the final video reflects the user's edits.

    Args:
        workflow_id:   UUID string of an existing DRAFT_READY job.
        approved_data: Optional dict with user-edited fields:
                       ``script``, ``storyboard``, ``avatar_profiles``.
    Returns:
        ``workflow_id`` (str UUID).
    """
    wf_id = uuid.UUID(workflow_id)
    logger.info("[%s] Phase 2 – Starting render (Stages 6-11)", wf_id)

    async with AsyncSessionLocal() as db:
        async with db.begin():
            result = await db.execute(select(VideoAdJob).where(VideoAdJob.id == wf_id))
            job: VideoAdJob | None = result.scalars().first()

            if job is None:
                raise ValueError(f"Workflow {workflow_id} not found in DB.")
            if job.status not in ("DRAFT_READY", "PENDING_RENDER", "RENDER_FAILED"):
                raise ValueError(
                    f"Workflow {workflow_id} is not ready to render "
                    f"(current status: {job.status}). "
                    "Only DRAFT_READY or PENDING_RENDER jobs can be rendered."
                )

            job.status = "RENDER_RUNNING"

            # ── Merge user edits (if any) ──────────────────────────────────
            if approved_data:
                if "script" in approved_data and approved_data["script"]:
                    logger.info("[%s] Using user-edited script.", wf_id)
                    job.script = approved_data["script"]
                if "storyboard" in approved_data and approved_data["storyboard"]:
                    logger.info("[%s] Using user-edited storyboard.", wf_id)
                    job.storyboard = approved_data["storyboard"]
                if "avatar_profiles" in approved_data and approved_data["avatar_profiles"]:
                    logger.info("[%s] Using user-edited avatar profiles.", wf_id)
                    job.avatar_profiles = approved_data["avatar_profiles"]

            # Read values from DB (may be user-edited)
            script        = job.script
            storyboard    = job.storyboard or []
            avatars        = job.avatar_profiles or []
            camera_plan   = job.camera_plan or []

            # If user edited the storyboard, re-run cinematography on the new scenes
            if approved_data and "storyboard" in approved_data:
                logger.info("[%s] Re-running cinematography on edited storyboard.", wf_id)
                camera_plan = await CinematographyEngine.plan(storyboard)
                job.camera_plan = camera_plan

            try:
                # ── Stage 6: Image Generation ──────────────────────────────
                logger.info("[%s] Stage 6 – Image Generation", wf_id)
                keyframes = await ImageGenerationEngine.generate_keyframes(camera_plan, avatars)
                job.keyframe_urls = [kf["image_url"] for kf in keyframes]

                # ── Stage 7: Video Generation ──────────────────────────────
                logger.info("[%s] Stage 7 – Video Generation", wf_id)
                clips = await VideoGenerationEngine.generate_clips(keyframes, camera_plan, workflow_id=str(wf_id))
                job.clip_urls = [c["clip_url"] for c in clips]
                job.status = "CLIPS_READY"

                # ── Stage 8: Continuity Engine ─────────────────────────────
                logger.info("[%s] Stage 8 – Continuity Check", wf_id)
                validated_clips, flagged_scenes = await ContinuityEngine.enforce(clips)
                if flagged_scenes:
                    logger.warning(
                        "[%s] %d scene(s) flagged for continuity drift: %s",
                        wf_id, len(flagged_scenes), flagged_scenes,
                    )

                # ── Stage 9: Audio Engine ──────────────────────────────────
                logger.info("[%s] Stage 9 – Audio Synthesis", wf_id)
                # Detect language from creative brief for native TTS voice
                from services.video_ads.agents.script_writer import detect_language
                language = detect_language(job.creative_brief or "")
                audio = await AudioEngine.synthesise(script, str(wf_id), language=language)
                job.audio_url = audio.get("mixed_audio_url")

                # ── Stage 10: Ad Reviewer ──────────────────────────────────
                logger.info("[%s] Stage 10 – Ad Review", wf_id)
                review = await AdReviewerAgent.review(
                    script=script,
                    validated_clips=validated_clips,
                    audio=audio,
                    flagged_scenes=flagged_scenes,
                )
                job.review_result = {
                    "approved": review.approved,
                    "score":    review.score,
                    "issues":   review.issues,
                }

                if not review.approved:
                    job.status = "REVIEW_FAILED"
                    job.error_message = "; ".join(review.issues)
                    logger.warning("[%s] Review failed — aborting render.", wf_id)
                    return str(wf_id)

                # ── Stage 11: Final Render ─────────────────────────────────
                logger.info("[%s] Stage 11 – Final Render", wf_id)
                final_video_url = await FinalRenderService.stitch_and_encode(
                    clip_urls=[c["clip_url"] for c in validated_clips],
                    audio=audio,
                    workflow_id=str(wf_id),
                )
                job.final_video_url = final_video_url
                job.status = "COMPLETED"
                logger.info("[%s] COMPLETED — %s", wf_id, final_video_url)

            except Exception as exc:
                logger.exception("[%s] Render failed: %s", wf_id, exc)
                job.status = "RENDER_FAILED"
                job.error_message = str(exc)

    return str(wf_id)


# ============================================================================
# LEGACY — Full pipeline (kept for backward compatibility)
# ============================================================================

async def start_video_ads_workflow(request_data: Dict, workflow_id: str | None = None) -> str:
    """Run the full 11-stage pipeline in one shot (no human review pause).
    Calls generate_draft then render_video sequentially.
    """
    wf_id = await generate_draft(request_data, workflow_id=workflow_id)
    return await render_video(wf_id)
