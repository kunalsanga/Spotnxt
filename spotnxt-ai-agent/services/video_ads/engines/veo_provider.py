"""services/video_ads/engines/veo_provider.py

Google Veo video generation provider.

Uses the Google GenAI SDK (already in requirements.txt as google-genai)
to call Veo 3 for text-to-video or image-to-video generation.

Docs: https://cloud.google.com/vertex-ai/generative-ai/docs/video/generate-videos
"""

import asyncio
import logging
import tempfile
import os
import time
from typing import Optional

from agents.config import agent_config
from services.video_ads.engines.s3_upload import upload_file

logger = logging.getLogger(__name__)

async def generate_clip_via_veo(
    prompt: str,
    workflow_id: str,
    scene_idx: int,
    image_url: Optional[str] = None,
) -> str:
    """Generate a short video clip via Google Veo and upload to S3."""
    if not os.getenv("GCP_PROJECT_ID"):
        raise RuntimeError("GCP_PROJECT_ID is not set in environment.")

    from google import genai
    from google.genai import types

    client = genai.Client(
        vertexai=True,
        project=os.getenv("GCP_PROJECT_ID"),
        location=os.getenv("GCP_LOCATION")
    )

    logger.info("[Veo] Generating clip for scene %d (workflow=%s) via Vertex AI", scene_idx, workflow_id)

    # 1. Download the keyframe image from S3 if provided
    img_bytes = None
    if image_url and image_url.startswith("s3://"):
        logger.info("[Veo] Downloading keyframe for Image-to-Video: %s", image_url)
        from services.video_ads.engines.s3_upload import download_file
        # On Windows, NamedTemporaryFile holds an exclusive lock while open,
        # so we must close it before boto3 can write to it.
        tmp_img = tempfile.NamedTemporaryFile(suffix=".jpg", delete=False)
        tmp_path = tmp_img.name
        tmp_img.close()  # release the file lock
        try:
            await download_file(image_url, tmp_path)
            with open(tmp_path, "rb") as f:
                img_bytes = f.read()
        finally:
            os.unlink(tmp_path)

    def _sync_gen_and_poll():
        # Build the image object if we have keyframe bytes
        image_obj = None
        if img_bytes:
            image_obj = types.Image(image_bytes=img_bytes, mime_type="image/jpeg")
            logger.info("[Veo] Using Image-to-Video mode with keyframe (%d bytes)", len(img_bytes))
        else:
            logger.info("[Veo] Using Text-to-Video mode (no keyframe)")

        max_retries = 2
        for attempt in range(max_retries + 1):
            try:
                # The SDK expects prompt=str and image=Image (separate params)
                gen_kwargs = {
                    "model": "veo-2.0-generate-001",
                    "prompt": prompt,  # must be a plain string
                }
                if image_obj:
                    gen_kwargs["image"] = image_obj

                operation = client.models.generate_videos(**gen_kwargs)
                
                while not operation.done:
                    time.sleep(10)
                    operation = client.operations.get(operation=operation)
                    
                if operation.error:
                    error_msg = str(operation.error)
                    if "Deadline exceeded" in error_msg and attempt < max_retries:
                        logger.warning("[Veo] Deadline exceeded on attempt %d. Retrying in 10s...", attempt + 1)
                        time.sleep(10)
                        continue
                    raise RuntimeError(f"Veo task failed: {operation.error}")
                    
                if hasattr(operation, "response") and operation.response and operation.response.generated_videos:
                    return operation.response.generated_videos[0].video.video_bytes
                elif hasattr(operation, "result") and operation.result and operation.result.generated_videos:
                    return operation.result.generated_videos[0].video.video_bytes
                else:
                    raise RuntimeError(f"Veo returned no video data. Full response: {dir(operation)}")
                    
            except Exception as e:
                # If image-to-video fails on first attempt, fall back to text-only
                if image_obj and attempt == 0 and "Deadline exceeded" not in str(e):
                    logger.warning("[Veo] Image-to-Video failed: %s — falling back to Text-to-Video", e)
                    image_obj = None  # disable image for retry
                    continue
                if "Deadline exceeded" in str(e) and attempt < max_retries:
                    logger.warning("[Veo] Deadline exceeded on attempt %d. Retrying in 10s...", attempt + 1)
                    time.sleep(10)
                    continue
                raise

    try:
        video_bytes = await asyncio.to_thread(_sync_gen_and_poll)

        if not video_bytes:
            raise RuntimeError("Veo response contained no video data.")

        # Save to temp file and upload to S3
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tmp:
            tmp.write(video_bytes)
            tmp_path = tmp.name

        try:
            blob_path = f"{workflow_id}/clips/scene_{scene_idx:02d}_veo.mp4"
            clip_uri  = await upload_file(tmp_path, blob_path, content_type="video/mp4")
            logger.info("[Veo] Scene %d clip uploaded: %s", scene_idx, clip_uri)
            return clip_uri
        finally:
            os.unlink(tmp_path)

    except Exception as exc:
        logger.error("[Veo] Scene %d generation failed: %s", scene_idx, exc)
        raise
