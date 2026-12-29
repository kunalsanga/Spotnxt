"""services/video_ads/engines/image_gen.py

Image Generation Engine — generates keyframe images from storyboard scenes
using the Runway ML image generation API (or falls back to a Google Vertex
AI Imagen call if configured).

Runway image API: https://docs.dev.runway.com/api-reference
Vertex Imagen:    https://cloud.google.com/vertex-ai/generative-ai/docs/image/generate-images
"""

import asyncio
import logging
import tempfile
import os
from typing import List, Dict

from config import settings
from agents.config import agent_config
from services.video_ads.engines.s3_upload import upload_bytes, S3_BUCKET, S3_PREFIX

logger = logging.getLogger(__name__)

def _build_prompt(scene: Dict, avatars: List[Dict]) -> str:
    """Compose a rich image-generation prompt for a single scene."""
    desc     = scene.get("description", "")
    supertext = scene.get("supertext", "")
    action   = scene.get("action", "")
    cin      = scene.get("cinematography", {})
    shot     = cin.get("shot", "medium")
    lens     = cin.get("lens", "50mm")
    light    = cin.get("lighting", "natural")
    avatar_desc = ", ".join(av["archetype"] for av in avatars) if avatars else "professional people"
    return (
        f"Cinematic advertisement still frame. "
        f"{shot} shot, {lens} lens, {light} lighting. "
        f"Characters: {avatar_desc}. "
        f"Scene: {desc}. "
        f"Action: {action}. "
        f"{'On-screen text: ' + supertext + '.' if supertext else ''} "
        "Ultra-realistic, 4K, commercial photography quality."
    ).strip()

async def _generate_via_imagen(prompt: str) -> bytes:
    """Call Google Imagen 3 model via Vertex AI and return image bytes."""
    import os
    if not os.getenv("GCP_PROJECT_ID"):
        raise RuntimeError("GCP_PROJECT_ID is not set.")

    from google import genai
    from google.genai import types
    
    client = genai.Client(
        vertexai=True,
        project=os.getenv("GCP_PROJECT_ID"),
        location=os.getenv("GCP_LOCATION")
    )

    def _sync_gen():
        return client.models.generate_images(
            prompt=prompt,
            model="imagen-3.0-generate-001",
            config=types.GenerateImagesConfig(
                number_of_images=1,
                aspect_ratio="16:9",
                output_mime_type="image/jpeg"
            )
        )

    result = await asyncio.to_thread(_sync_gen)

    if getattr(result, "generated_images", None):
        return result.generated_images[0].image.image_bytes
    elif getattr(result, "images", None):
        return result.images[0].image.image_bytes
    else:
        raise RuntimeError(f"Google Imagen returned unknown response format: {dir(result)}")

class ImageGenerationEngine:
    """Generates keyframe images via Google Imagen and uploads them to S3."""

    @classmethod
    async def generate_keyframes(cls, camera_plan: List[Dict], avatars: List[Dict]) -> List[Dict]:
        """Generate one keyframe image per scene.

        Args:
            camera_plan: List of scene dicts enriched with cinematography data.
            avatars:     Avatar profiles from AvatarCastingAgent.
        Returns:
            List of dicts: ``{scene, prompt, image_url}``.
        """
        keyframes: List[Dict] = []

        for i, scene in enumerate(camera_plan):
            scene_idx = scene["scene"]
            prompt    = _build_prompt(scene, avatars)
            image_url = f"s3://{S3_BUCKET}/{S3_PREFIX}/keyframes/scene_{scene_idx:02d}.jpg"

            # Rate-limit: wait 15s between calls to avoid Google 429 errors
            if i > 0:
                logger.info("[ImageGen] Waiting 15s to respect Imagen rate limit...")
                await asyncio.sleep(15)

            try:
                logger.info("[ImageGen] Generating keyframe for scene %d via Imagen", scene_idx)
                img_bytes = await _generate_via_imagen(prompt)
                blob_path = f"keyframes/scene_{scene_idx:02d}.jpg"
                image_url = await upload_bytes(img_bytes, blob_path, content_type="image/jpeg")
                logger.info("[ImageGen] Scene %d keyframe uploaded: %s", scene_idx, image_url)
            except Exception as exc:
                logger.error("[ImageGen] Scene %d failed: %s — using placeholder.", scene_idx, exc)

            keyframes.append({"scene": scene_idx, "prompt": prompt, "image_url": image_url})

        return keyframes

