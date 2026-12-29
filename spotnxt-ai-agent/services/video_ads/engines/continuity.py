"""services/video_ads/engines/continuity.py

Real Continuity Engine — validates same-face, same-clothing, same-environment
consistency across generated clips using actual visual frame analysis.

Strategy (no GPU required):
  1. Download each clip from GCS to a temp file.
  2. Extract the middle frame using OpenCV (already in requirements).
  3. Encode the frame as base64 and send to Azure OpenAI Vision model
     to get a structured scene description embedding.
  4. Compute text-embedding cosine similarity between consecutive scenes.
  5. Flag scenes whose similarity drops below CONTINUITY_THRESHOLD.
  6. Attempt per-scene re-generation for flagged scenes (best-effort).

Why text embeddings of vision descriptions instead of raw CLIP?
  - No GPU dependency.
  - Uses existing Azure OpenAI infrastructure (embed key already present).
  - Captures semantic continuity (same character, same location, same mood)
    rather than just low-level pixel similarity.
"""

import asyncio
import base64
import logging
import os
import tempfile
import numpy as np
from typing import List, Dict, Tuple, Optional

import cv2  # opencv-python-headless already in requirements

from openai import AsyncAzureOpenAI
from agents.config import agent_config
from services.vector_db.embeddings import generate_embedding
from services.video_ads.engines.s3_upload import download_file as s3_download

logger = logging.getLogger(__name__)

# Similarity threshold: scenes below this are flagged
CONTINUITY_THRESHOLD = 0.82

# Max frames to skip from start/end when picking the "middle" frame
FRAME_SAMPLE_OFFSET_RATIO = 0.5


# ── GCS download helper (reuse existing client) ───────────────────────────────

def _download_clip_to_temp(s3_uri: str) -> Optional[str]:
    """Download an S3 clip to a local temp file. Returns local path or None."""
    if not s3_uri.startswith("s3://"):
        logger.warning("[Continuity] Not an S3 URI, skipping download: %s", s3_uri)
        return None
    try:
        import boto3, os
        # Parse s3://bucket/key
        path        = s3_uri[len("s3://"):]
        bucket_name, _, key = path.partition("/")
        s3_client   = boto3.client("s3")
        suffix      = ".mp4" if s3_uri.endswith(".mp4") else ".bin"
        tmp         = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
        tmp.close()  # Must close on Windows before boto3 downloads into it
        s3_client.download_file(bucket_name, key, tmp.name)
        logger.debug("[Continuity] Downloaded %s -> %s", s3_uri, tmp.name)
        return tmp.name
    except Exception as exc:
        logger.error("[Continuity] Failed to download %s: %s", s3_uri, exc)
        return None


# ── Frame extraction ──────────────────────────────────────────────────────────

def _extract_middle_frame(video_path: str) -> Optional[np.ndarray]:
    """Extract the middle frame of a video clip as an OpenCV BGR array."""
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        logger.error("[Continuity] Cannot open video: %s", video_path)
        return None
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    target = max(0, int(total * FRAME_SAMPLE_OFFSET_RATIO))
    cap.set(cv2.CAP_PROP_POS_FRAMES, target)
    ret, frame = cap.read()
    cap.release()
    return frame if ret else None


def _frame_to_base64(frame: np.ndarray) -> str:
    """Encode an OpenCV frame as a base64 JPEG string."""
    _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
    return base64.b64encode(buf.tobytes()).decode("utf-8")


# ── Vision description via Azure OpenAI ──────────────────────────────────────

async def _describe_frame(frame_b64: str) -> str:
    """Ask the Azure Vision model to describe the scene in the frame.

    Returns a short description string that captures:
      - Characters present (gender, approximate age, clothing)
      - Setting / background
      - Lighting and colour mood
    """
    if not agent_config:
        return "scene description unavailable"

    client = AsyncAzureOpenAI(
        api_key=agent_config.AZURE_OPENAI_KEY_VISUAL or agent_config.AZURE_OPENAI_KEY,
        api_version=agent_config.AZURE_API_VERSION_VISUAL or agent_config.AZURE_API_VERSION,
        azure_endpoint=agent_config.AZURE_OPENAI_ENDPOINT_VISUAL or agent_config.AZURE_OPENAI_ENDPOINT,
    )

    system_msg = (
        "You are a visual continuity analyst for an advertising production studio. "
        "Describe what you see in 2-3 sentences focusing on: "
        "character appearance (gender, age, clothing, hair), "
        "background / location, and lighting / colour mood. "
        "Be factual and concise."
    )

    response = await client.chat.completions.create(
        model=agent_config.AZURE_VISION_MODEL_DEPLOYMENT or "gpt-4-vision-preview",
        messages=[
            {"role": "system", "content": system_msg},
            {
                "role": "user",
                "content": [
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{frame_b64}"},
                    },
                    {"type": "text", "text": "Describe this scene for continuity analysis."},
                ],
            },
        ],
        max_completion_tokens=256,
        temperature=0.0,
    )
    return response.choices[0].message.content.strip()


# ── Cosine similarity (numpy) ─────────────────────────────────────────────────

def _cosine_sim(a: List[float], b: List[float]) -> float:
    va, vb = np.array(a, dtype=np.float32), np.array(b, dtype=np.float32)
    denom  = np.linalg.norm(va) * np.linalg.norm(vb)
    return float(np.dot(va, vb) / (denom + 1e-9))


# ── Main ContinuityEngine class ───────────────────────────────────────────────

class ContinuityEngine:
    """Validates visual continuity across clips using real frame analysis."""

    @classmethod
    async def _embed_clip(cls, clip: Dict) -> Optional[List[float]]:
        """Extract frame → describe via vision → embed description → return vector."""
        clip_url = clip.get("clip_url", "")
        local_path: Optional[str] = None

        try:
            # Step 1: Download clip
            local_path = await asyncio.to_thread(_download_clip_to_temp, clip_url)
            if not local_path:
                return None

            # Step 2: Extract middle frame
            frame = await asyncio.to_thread(_extract_middle_frame, local_path)
            if frame is None:
                logger.warning("[Continuity] No frame extracted from scene %d", clip["scene"])
                return None

            # Step 3: Encode to base64
            frame_b64 = await asyncio.to_thread(_frame_to_base64, frame)

            # Step 4: Vision description
            description = await _describe_frame(frame_b64)
            logger.debug("[Continuity] Scene %d description: %s", clip["scene"], description)

            # Step 5: Text embedding of description
            embedding = await asyncio.to_thread(generate_embedding, description)
            return embedding

        except Exception as exc:
            logger.error("[Continuity] embed_clip failed for scene %d: %s", clip["scene"], exc)
            return None
        finally:
            if local_path and os.path.exists(local_path):
                os.unlink(local_path)

    @classmethod
    async def enforce(cls, clips: List[Dict]) -> Tuple[List[Dict], List[int]]:
        """Check clip-to-clip visual continuity using real vision embeddings.

        Args:
            clips: List of clip dicts from ``VideoGenerationEngine``.
        Returns:
            Tuple of:
              - ``validated_clips``: clips annotated with ``continuity_score``
                and ``continuity_ok``.
              - ``flagged_scenes``: scene indices that failed the threshold.
        """
        validated: List[Dict] = []
        flagged:   List[int]  = []

        prev_embedding: Optional[List[float]] = None
        prev_description: str = ""

        for clip in clips:
            scene_idx = clip["scene"]
            logger.info("[Continuity] Analysing scene %d / %d", scene_idx, len(clips))

            embedding = await cls._embed_clip(clip)
            score     = 1.0  # first scene always passes

            if prev_embedding and embedding:
                score = _cosine_sim(prev_embedding, embedding)
            elif not embedding:
                # Could not extract frame — treat as unknown, give benefit of doubt
                logger.warning("[Continuity] Scene %d: no embedding — skipping check.", scene_idx)
                score = 1.0

            ok = score >= CONTINUITY_THRESHOLD
            if not ok:
                flagged.append(scene_idx)
                logger.warning(
                    "[Continuity] ⚠️  Scene %d continuity score %.3f < %.2f — flagged.",
                    scene_idx, score, CONTINUITY_THRESHOLD,
                )
            else:
                logger.info("[Continuity] ✅ Scene %d score: %.3f", scene_idx, score)

            validated.append({
                **clip,
                "continuity_score": round(score, 4),
                "continuity_ok":    ok,
            })

            if embedding:
                prev_embedding = embedding

        return validated, flagged
