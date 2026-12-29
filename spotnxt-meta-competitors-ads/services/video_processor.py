import cv2
import base64
import tempfile
import os
import httpx
import logging
import numpy as np
import asyncio
from typing import List

logger = logging.getLogger("video_processor")


class VideoProcessor:
    """
    Downloads video clips, extracts timeline keyframes via OpenCV, 
    and returns JPEG Base64 data URLs for Vision AI inspection.
    """

    @staticmethod
    async def extract_frames_as_base64(
        video_url: str, 
        num_frames: int = 5, 
        timeout: float = 10.0,
        max_size_mb: float = 25.0
    ) -> List[str]:
        """
        Downloads video from URL, samples evenly distributed keyframes, 
        resizes to max 768px for LLM Vision optimization, and returns base64 data URLs.
        """
        if not video_url or not (video_url.startswith("http://") or video_url.startswith("https://")):
            return []

        temp_video_path = None
        frames_base64 = []

        try:
            # 1. Prepare temporary file
            fd, temp_video_path = tempfile.mkstemp(suffix=".mp4")
            os.close(fd)

            logger.info(f"🎬 [VIDEO_PROCESSOR] Downloading video asset for keyframe extraction...")
            logger.info(f"🎬 [VIDEO_PROCESSOR] Source URL: {video_url[:100]}...")

            total_bytes = 0
            max_bytes = int(max_size_mb * 1024 * 1024)

            # 2. Download video with timeout and size cap
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            }
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
                async with client.stream("GET", video_url, headers=headers) as response:
                    response.raise_for_status()
                    content_length = response.headers.get("content-length")
                    if content_length and int(content_length) > max_bytes:
                        logger.warning(f"⚠️ [VIDEO_PROCESSOR] Video size ({int(content_length)/(1024*1024):.1f}MB) exceeds max cap ({max_size_mb}MB). Skipping frame extraction.")
                        return []

                    with open(temp_video_path, "wb") as f:
                        async for chunk in response.aiter_bytes():
                            total_bytes += len(chunk)
                            if total_bytes > max_bytes:
                                logger.warning(f"⚠️ [VIDEO_PROCESSOR] Download exceeded max size cap ({max_size_mb}MB). Aborting download.")
                                return []
                            f.write(chunk)

            size_mb = total_bytes / (1024 * 1024)
            logger.info(f"🎬 [VIDEO_PROCESSOR] Downloaded video ({size_mb:.2f} MB). Slicing {num_frames} keyframes with OpenCV...")

            # 3. Process video in thread pool to prevent blocking async loop
            frames_base64 = await asyncio.to_thread(
                VideoProcessor._process_video_sync,
                temp_video_path,
                num_frames
            )

            logger.info(f"🎬 [VIDEO_PROCESSOR] Successfully extracted {len(frames_base64)} keyframe payload(s).")

        except Exception as e:
            logger.warning(f"⚠️ [VIDEO_PROCESSOR] Video frame extraction failed: {e}")
        finally:
            # 4. Clean up temporary video file
            if temp_video_path and os.path.exists(temp_video_path):
                try:
                    os.remove(temp_video_path)
                except Exception as cleanup_err:
                    logger.warning(f"⚠️ [VIDEO_PROCESSOR] Temporary file cleanup error: {cleanup_err}")

        return frames_base64

    @staticmethod
    def _process_video_sync(video_path: str, num_frames: int) -> List[str]:
        """Synchronous OpenCV keyframe extraction and resize logic."""
        frames = []
        cap = cv2.VideoCapture(video_path)

        try:
            if not cap.isOpened():
                logger.error(f"❌ [VIDEO_PROCESSOR] OpenCV failed to open file: {video_path}")
                return []

            total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            fps = cap.get(cv2.CAP_PROP_FPS)

            if total_frames <= 0:
                logger.warning(f"⚠️ [VIDEO_PROCESSOR] Video has 0 frames.")
                return []

            # Calculate indices for 5 evenly spaced timeline frames (e.g. 0%, 25%, 50%, 75%, 100%)
            if total_frames <= num_frames:
                indices = list(range(total_frames))
            else:
                indices = np.linspace(0, total_frames - 1, num_frames, dtype=int).tolist()

            for frame_idx in indices:
                cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
                ret, frame = cap.read()
                if ret:
                    # Resize for Vision LLM analysis (max 768px dimension)
                    original_h, original_w = frame.shape[:2]
                    max_dim = 768
                    if original_w > max_dim or original_h > max_dim:
                        scale = max_dim / float(max(original_w, original_h))
                        frame = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)

                    # Encode to JPEG Base64
                    success, buffer = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 60])
                    if success:
                        jpg_as_text = base64.b64encode(buffer).decode("utf-8")
                        data_url = f"data:image/jpeg;base64,{jpg_as_text}"
                        frames.append(data_url)
        except Exception as e:
            logger.error(f"❌ [VIDEO_PROCESSOR] OpenCV processing error: {e}")
        finally:
            cap.release()

        return frames
