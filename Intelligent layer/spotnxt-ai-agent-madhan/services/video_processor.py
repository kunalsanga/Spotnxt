import cv2
import base64
import tempfile
import os
import httpx
import logging
import numpy as np
import asyncio

logger = logging.getLogger(__name__)

class VideoProcessor:
    @staticmethod
    async def extract_frames_as_base64(video_url: str, num_frames: int = 5) -> list[str]:
        """
        Downloads video, extracts key frames, and returns them as base64 data URLs.
        """
        if not video_url:
            return []

        temp_video_path = None
        frames_base64 = []

        try:
            # 1. Download Video
            # Create a temp file path but don't open it yet
            fd, temp_video_path = tempfile.mkstemp(suffix=".mp4")
            os.close(fd) # Close the file descriptor, we'll write to it later
                
            logger.info(f"🎬 [VIDEO_PROCESSOR] ═══════════════════════════════════════")
            logger.info(f"🎬 [VIDEO_PROCESSOR] STARTING VIDEO ANALYSIS PIPELINE")
            logger.info(f"🎬 [VIDEO_PROCESSOR] ═══════════════════════════════════════")
            logger.info(f"🎬 [VIDEO_PROCESSOR] Step 1/3: Downloading video...")
            logger.info(f"🎬 [VIDEO_PROCESSOR]   Source URL: {video_url[:120]}...")
            
            total_bytes = 0
            async with httpx.AsyncClient() as client:
                async with client.stream("GET", video_url, follow_redirects=True) as response:
                    response.raise_for_status()
                    content_length = response.headers.get("content-length", "unknown")
                    content_type = response.headers.get("content-type", "unknown")
                    logger.info(f"🎬 [VIDEO_PROCESSOR]   Content-Type: {content_type}")
                    logger.info(f"🎬 [VIDEO_PROCESSOR]   Content-Length: {content_length} bytes")
                    with open(temp_video_path, "wb") as f:
                        async for chunk in response.aiter_bytes():
                            f.write(chunk)
                            total_bytes += len(chunk)
            
            size_mb = total_bytes / (1024 * 1024)
            logger.info(f"🎬 [VIDEO_PROCESSOR]   ✅ Downloaded: {size_mb:.2f} MB")

            # 2. Open Video & Process (Run in thread to avoid blocking async loop)
            logger.info(f"🎬 [VIDEO_PROCESSOR] Step 2/3: Extracting {num_frames} key frames with OpenCV...")
            # OpenCV is blocking, so we wrap it
            frames_base64 = await asyncio.to_thread(
                VideoProcessor._process_video_sync, 
                temp_video_path, 
                num_frames
            )
            
            logger.info(f"🎬 [VIDEO_PROCESSOR] Step 3/3: Frame extraction complete!")
            logger.info(f"🎬 [VIDEO_PROCESSOR]   Total frames extracted: {len(frames_base64)}")
            if frames_base64:
                avg_size_kb = sum(len(f) for f in frames_base64) / len(frames_base64) / 1024
                logger.info(f"🎬 [VIDEO_PROCESSOR]   Avg frame payload size: {avg_size_kb:.1f} KB (base64)")
            logger.info(f"🎬 [VIDEO_PROCESSOR] ═══════════════════════════════════════")

        except Exception as e:
            logger.error(f"[VIDEO_PROCESSOR] Error processing video: {e}")
        finally:
            # 5. Cleanup (or keep for debugging)
            if temp_video_path and os.path.exists(temp_video_path):
                keep_temp = os.environ.get("KEEP_VIDEO_TEMP", "0") == "1"
                if keep_temp:
                    logger.info(f"🎬 [VIDEO_PROCESSOR] ⚠️ KEEP_VIDEO_TEMP=1 → Temp file PRESERVED at:")
                    logger.info(f"🎬 [VIDEO_PROCESSOR]   📁 {temp_video_path}")
                    logger.info(f"🎬 [VIDEO_PROCESSOR]   You can open this file to inspect the downloaded video.")
                else:
                    try:
                        os.remove(temp_video_path)
                        logger.info(f"🎬 [VIDEO_PROCESSOR] 🗑️ Cleaned up temp file: {temp_video_path}")
                        logger.info(f"🎬 [VIDEO_PROCESSOR]   (Set KEEP_VIDEO_TEMP=1 in env to preserve temp files)")
                    except Exception as cleanup_error:
                        logger.warning(f"[VIDEO_PROCESSOR] Failed to cleanup {temp_video_path}: {cleanup_error}")

        return frames_base64

    @staticmethod
    def _process_video_sync(video_path: str, num_frames: int) -> list[str]:
        """Synchronous part of video processing using OpenCV"""
        frames = []
        cap = cv2.VideoCapture(video_path)
        
        try:
            if not cap.isOpened():
                logger.error(f"❌ [VIDEO_PROCESSOR] Failed to open video file: {video_path}")
                return []

            # --- VIDEO METADATA ---
            total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            fps = cap.get(cv2.CAP_PROP_FPS)
            width_px = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            height_px = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            duration_sec = total_frames / fps if fps > 0 else 0
            
            logger.info(f"🎬 [VIDEO_PROCESSOR] ────────────────────────────────")
            logger.info(f"🎬 [VIDEO_PROCESSOR] VIDEO METADATA:")
            logger.info(f"🎬 [VIDEO_PROCESSOR]   Resolution: {width_px}x{height_px}")
            logger.info(f"🎬 [VIDEO_PROCESSOR]   FPS: {fps:.2f}")
            logger.info(f"🎬 [VIDEO_PROCESSOR]   Total Frames: {total_frames}")
            logger.info(f"🎬 [VIDEO_PROCESSOR]   Duration: {duration_sec:.2f}s ({duration_sec/60:.1f} min)")
            logger.info(f"🎬 [VIDEO_PROCESSOR] ────────────────────────────────")
            
            if total_frames == 0:
                logger.warning(f"⚠️ [VIDEO_PROCESSOR] Video has 0 frames, cannot extract.")
                return []
            
            # Calculate Frame Indices (0%, 25%, 50%, 75%, 100%)
            if total_frames <= num_frames:
                indices = list(range(total_frames))
            else:
                indices = np.linspace(0, total_frames - 1, num_frames, dtype=int).tolist()
            
            # Log the sampling strategy
            logger.info(f"🎬 [VIDEO_PROCESSOR] FRAME SAMPLING STRATEGY:")
            logger.info(f"🎬 [VIDEO_PROCESSOR]   Requested frames: {num_frames}")
            logger.info(f"🎬 [VIDEO_PROCESSOR]   Selected indices: {indices}")
            for idx, frame_idx in enumerate(indices):
                timestamp = frame_idx / fps if fps > 0 else 0
                pct = (frame_idx / max(total_frames - 1, 1)) * 100
                logger.info(f"🎬 [VIDEO_PROCESSOR]   Frame {idx+1}: index={frame_idx} → {timestamp:.2f}s ({pct:.0f}% of video)")

            # Extract Frames
            logger.info(f"🎬 [VIDEO_PROCESSOR] EXTRACTING FRAMES:")
            for frame_num, i in enumerate(indices):
                cap.set(cv2.CAP_PROP_POS_FRAMES, i)
                ret, frame = cap.read()
                if ret:
                    # Resize for LLM analysis (max 768px for text readability)
                    original_h, original_w = frame.shape[:2]
                    max_dimension = 768
                    resized = False
                    if original_w > max_dimension or original_h > max_dimension:
                        scaling_factor = max_dimension / float(max(original_w, original_h))
                        new_w = int(original_w * scaling_factor)
                        new_h = int(original_h * scaling_factor)
                        frame = cv2.resize(frame, None, fx=scaling_factor, fy=scaling_factor, interpolation=cv2.INTER_AREA)
                        resized = True
                    else:
                        new_w, new_h = original_w, original_h

                    # Encode to JPEG
                    _, buffer = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 60])
                    jpg_as_text = base64.b64encode(buffer).decode('utf-8')
                    data_url = f"data:image/jpeg;base64,{jpg_as_text}"
                    frames.append(data_url)
                    
                    timestamp = i / fps if fps > 0 else 0
                    resize_info = f"{original_w}x{original_h} → {new_w}x{new_h}" if resized else f"{original_w}x{original_h} (no resize)"
                    logger.info(f"🎬 [VIDEO_PROCESSOR]   ✅ Frame {frame_num+1}/{len(indices)}: "
                               f"@{timestamp:.2f}s | {resize_info} | "
                               f"JPEG size: {len(buffer)/1024:.1f}KB")
                else:
                    timestamp = i / fps if fps > 0 else 0
                    logger.warning(f"🎬 [VIDEO_PROCESSOR]   ❌ Frame {frame_num+1}/{len(indices)}: "
                                  f"Failed to read frame at index {i} (@{timestamp:.2f}s)")
            
            logger.info(f"🎬 [VIDEO_PROCESSOR] ────────────────────────────────")
            logger.info(f"🎬 [VIDEO_PROCESSOR] RESULT: Extracted {len(frames)}/{len(indices)} frames successfully")
            logger.info(f"🎬 [VIDEO_PROCESSOR] ────────────────────────────────")
            return frames
            
        except Exception as e:
            logger.error(f"[VIDEO_PROCESSOR] OpenCV error: {e}")
            return []
        finally:
            cap.release()
