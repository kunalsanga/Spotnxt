"""services/video_ads/engines/video_gen.py

Video Generation Engine — generates short motion clips (4–8 sec each)
from keyframe images using the Runway Gen-4 image-to-video API.

Runway image-to-video docs:
  https://docs.dev.runway.com/api-reference/image-to-video
"""

import asyncio
import logging
import httpx
from typing import List, Dict

from config import settings
from services.video_ads.engines.s3_upload import upload_bytes, S3_BUCKET, S3_PREFIX

logger = logging.getLogger(__name__)

RUNWAY_I2V_URL = "https://api.dev.runwayml.com/v1/image_to_video"
RUNWAY_TASKS_URL = "https://api.dev.runwayml.com/v1/tasks"

# Duration per clip (seconds) — Runway Gen-4 supports 5 or 10
CLIP_DURATION = 5


def _build_motion_prompt(scene: Dict, camera_spec: Dict) -> str:
    """Compose a rich, cinematic motion prompt for Veo 2.0.

    Higher detail in the prompt dramatically improves Veo output quality.
    """
    movement  = camera_spec.get("movement", "static")
    shot      = camera_spec.get("shot", "medium")
    lens      = camera_spec.get("lens", "50mm")
    lighting  = camera_spec.get("lighting", "natural")
    desc      = scene.get("description", "")
    action    = scene.get("action", "")
    supertext = scene.get("supertext", "")

    return (
        f"Cinematic commercial advertisement. "
        f"{shot} shot on {lens} lens, {lighting} lighting. "
        f"Camera movement: {movement}. "
        f"Scene: {desc} "
        f"Action: {action} "
        f"{'On-screen text overlay: ' + supertext + '. ' if supertext else ''}"
        f"Ultra high quality, 4K resolution, professional color grading, "
        f"shallow depth of field, film grain, anamorphic lens flare. "
        f"Premium brand commercial aesthetic. Smooth cinematic motion."
    ).strip()


async def _image_to_video_runway(image_url: str, prompt: str) -> bytes:
    """Submit an image-to-video task to Runway Gen-4 and return MP4 bytes.

    Args:
        image_url: GCS URL of the keyframe (must be publicly accessible, or
                   pass base64 — see Runway docs for signed URL approach).
        prompt:    Motion prompt string.
    Returns:
        Raw MP4 bytes.
    """
    api_key = settings.RUNWAY_API_KEY
    if not api_key:
        raise RuntimeError("RUNWAY_API_KEY is not set.")

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "X-Runway-Version": "2024-11-06",
    }
    payload = {
        "model":          "gen4_turbo",
        "promptImage":    image_url,   # must be HTTPS or base64 data URI
        "promptText":     prompt,
        "duration":       CLIP_DURATION,
        "ratio":          "1280:768",
    }

    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(RUNWAY_I2V_URL, json=payload, headers=headers)
        if resp.status_code not in (200, 201):
            raise RuntimeError(f"Runway Gen-4 error {resp.status_code}: {resp.text}")
        task_id = resp.json()["id"]
        logger.info("[VideoGen] Runway task created: %s", task_id)
        return await _poll_for_video(client, task_id, headers)


async def _poll_for_video(
    client: httpx.AsyncClient,
    task_id: str,
    headers: dict,
    max_polls: int = 40,
    poll_interval: float = 5.0,
) -> bytes:
    """Poll Runway until the video task completes."""
    status_url = f"{RUNWAY_TASKS_URL}/{task_id}"
    for attempt in range(max_polls):
        await asyncio.sleep(poll_interval)
        resp = await client.get(status_url, headers=headers)
        data = resp.json()
        status = data.get("status")
        logger.debug("[VideoGen] Task %s | attempt %d | status: %s", task_id, attempt + 1, status)
        if status == "SUCCEEDED":
            output_url = data["output"][0]
            video_resp = await client.get(output_url, timeout=120.0)
            return video_resp.content
        elif status in ("FAILED", "CANCELLED"):
            raise RuntimeError(f"Runway task {task_id} ended with status: {status}")
    raise RuntimeError(f"Runway task {task_id} timed out.")


class VideoGenerationEngine:
    """Generates motion clips from keyframes via Google Veo and uploads to S3."""

    DEFAULT_PROVIDER = "veo"

    @classmethod
    async def generate_clips(
        cls,
        keyframes: List[Dict],
        camera_plan: List[Dict],
        workflow_id: str = "unknown",
    ) -> List[Dict]:
        """Generate one motion clip per keyframe scene.

        Args:
            keyframes:   Output from ``ImageGenerationEngine``.
            camera_plan: Enriched storyboard from ``CinematographyEngine``.
            workflow_id: Workflow UUID for S3 path namespacing.
        Returns:
            List of dicts: ``{scene, prompt, clip_url, provider}``.
        """
        plan_map: Dict[int, Dict] = {s["scene"]: s for s in camera_plan}
        clips: List[Dict] = []

        provider = settings.VIDEO_ADS_DEFAULT_PROVIDER.lower()

        for i, kf in enumerate(keyframes):
            scene_idx  = kf["scene"]
            plan_scene = plan_map.get(scene_idx, {})
            cin        = plan_scene.get("cinematography", {})
            prompt     = _build_motion_prompt(plan_scene, cin)
            clip_url   = f"s3://{S3_BUCKET}/{S3_PREFIX}/clips/scene_{scene_idx:02d}.mp4"

            # Rate-limit: wait between Veo calls to avoid Google 429 errors
            if i > 0:
                logger.info("[VideoGen] Waiting 15s between Veo calls...")
                await asyncio.sleep(15)

            try:
                if provider == "veo":
                    from services.video_ads.engines.veo_provider import generate_clip_via_veo
                    logger.info("[VideoGen] Using Google Veo for scene %d", scene_idx)
                    clip_url = await generate_clip_via_veo(
                        prompt=prompt,
                        workflow_id=workflow_id,
                        scene_idx=scene_idx,
                        image_url=kf["image_url"],
                    )
                else:
                    logger.info("[VideoGen] Using Runway Gen-4 for scene %d", scene_idx)
                    mp4_bytes = await _image_to_video_runway(kf["image_url"], prompt)
                    blob_path = f"clips/scene_{scene_idx:02d}.mp4"
                    clip_url  = await upload_bytes(mp4_bytes, blob_path, content_type="video/mp4")

                logger.info("[VideoGen] Scene %d clip: %s", scene_idx, clip_url)
            except Exception as exc:
                logger.error("[VideoGen] Scene %d failed: %s — using placeholder.", scene_idx, exc)

            clips.append({
                "scene":    scene_idx,
                "prompt":   prompt,
                "clip_url": clip_url,
                "provider": provider,
            })

        return clips

