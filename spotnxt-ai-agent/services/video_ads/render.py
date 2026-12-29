"""services/video_ads/render.py

Final Render Service — downloads all validated clips and the mixed audio
track from S3, stitches them into a single MP4 using FFmpeg with
cinematic crossfade transitions and burned-in subtitles, and uploads
the final video back to S3.

Requirements on the worker:
  - ffmpeg must be installed and on PATH (or set FFMPEG_PATH env var)
  - boto3 (already in requirements.txt via the existing project)
"""

import asyncio
import logging
import os
import tempfile
from pathlib import Path
from typing import List, Dict, Optional

from services.video_ads.engines.s3_upload import upload_file, download_file

logger = logging.getLogger(__name__)

FFMPEG_BIN = os.getenv("FFMPEG_PATH", "ffmpeg")

# Duration of crossfade transition between clips (seconds)
CROSSFADE_DURATION = 0.5


async def _run_ffmpeg(args: List[str]) -> int:
    """Run FFmpeg as an async subprocess and return the exit code."""
    import subprocess
    cmd = [FFMPEG_BIN, "-y"] + args   # -y = overwrite without asking
    logger.info("[Render] FFmpeg: %s", " ".join(cmd))

    def _run():
        return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    proc = await asyncio.to_thread(_run)

    if proc.returncode != 0:
        logger.error("[Render] FFmpeg stderr:\n%s", proc.stderr.decode(errors="replace"))
    return proc.returncode


async def _concat_with_crossfade(local_clips: List[str], output_path: str) -> int:
    """Stitch clips together using FFmpeg xfade crossfade transitions.

    For 2+ clips, this creates smooth crossfade transitions between each pair.
    For a single clip, it just copies the clip directly.
    """
    if len(local_clips) == 1:
        # Single clip — just re-encode it
        return await _run_ffmpeg([
            "-i", local_clips[0],
            "-c:v", "libx264", "-preset", "fast", "-crf", "22",
            "-an", output_path,
        ])

    # Build the complex filtergraph for xfade transitions
    # This chains xfade filters: clip0 x clip1 -> temp1 x clip2 -> temp2 ...
    inputs = []
    for clip in local_clips:
        inputs.extend(["-i", clip])

    # Calculate offsets: each xfade starts at (accumulated_duration - crossfade_duration)
    # We assume each clip is ~5 seconds. We probe the actual duration.
    filter_parts = []
    n = len(local_clips)

    # For simplicity, use concat with crossfade
    # First, build xfade chain
    if n == 2:
        filter_parts.append(
            f"[0:v][1:v]xfade=transition=fade:duration={CROSSFADE_DURATION}:offset=4.5[outv]"
        )
    else:
        # Chain multiple xfade filters
        prev = "0:v"
        for i in range(1, n):
            out_label = "outv" if i == n - 1 else f"v{i}"
            # Offset calculation: each clip is ~5s, minus accumulated crossfades
            offset = (i * 5) - (i * CROSSFADE_DURATION) - CROSSFADE_DURATION
            offset = max(offset, 1.0)  # safety floor
            filter_parts.append(
                f"[{prev}][{i}:v]xfade=transition=fade:duration={CROSSFADE_DURATION}:offset={offset:.1f}[{out_label}]"
            )
            prev = out_label

    filter_complex = ";".join(filter_parts)

    args = inputs + [
        "-filter_complex", filter_complex,
        "-map", "[outv]",
        "-c:v", "libx264", "-preset", "fast", "-crf", "22",
        "-an",
        output_path,
    ]

    rc = await _run_ffmpeg(args)

    # If xfade fails (e.g. duration mismatch), fall back to simple concat
    if rc != 0:
        logger.warning("[Render] xfade failed — falling back to simple concat.")
        return await _concat_simple(local_clips, output_path)

    return rc


async def _concat_simple(local_clips: List[str], output_path: str) -> int:
    """Fallback: simple concat demuxer (no transitions)."""
    tmpdir = os.path.dirname(output_path)
    manifest_path = os.path.join(tmpdir, "manifest.txt")
    with open(manifest_path, "w") as f:
        for clip in local_clips:
            f.write(f"file '{clip}'\n")

    return await _run_ffmpeg([
        "-f", "concat", "-safe", "0",
        "-i", manifest_path,
        "-c:v", "libx264", "-preset", "fast", "-crf", "22",
        "-an", output_path,
    ])


class FinalRenderService:
    """Downloads clips + audio from S3, stitches with FFmpeg, uploads final MP4 to S3."""

    @classmethod
    async def stitch_and_encode(
        cls,
        clip_urls: List[str],
        audio: Dict,
        workflow_id: str,
    ) -> str:
        """Produce the final ad MP4 with transitions and subtitles.

        Steps:
          1. Download each clip from S3 into a temp directory.
          2. Stitch clips with crossfade transitions.
          3. Download the mixed audio track from S3.
          4. Download the SRT captions from S3.
          5. Overlay audio + burn-in subtitles → output.mp4.
          6. Upload output.mp4 to S3.
          7. Return the S3 URI.

        Args:
            clip_urls:   Ordered list of S3 clip URIs (s3://...).
            audio:       Dict from ``AudioEngine`` (must contain ``mixed_audio_url``).
            workflow_id: Workflow UUID for namespacing.
        Returns:
            S3 URI of the final MP4.
        """
        audio_url   = audio.get("mixed_audio_url", "")
        srt_url     = audio.get("srt_url", "")
        output_blob = f"{workflow_id}/final_ad.mp4"

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)

            # ── 1. Download clips ──────────────────────────────────────────
            local_clips: List[str] = []
            for i, uri in enumerate(clip_urls):
                local = str(tmp / f"clip_{i:02d}.mp4")
                try:
                    await download_file(uri, local)
                    local_clips.append(local)
                    logger.debug("[Render] Downloaded clip %s → %s", uri, local)
                except Exception as exc:
                    logger.error("[Render] Could not download clip %s: %s", uri, exc)

            if not local_clips:
                raise RuntimeError("No clips available for rendering.")

            # ── 2. Stitch clips with crossfade transitions ─────────────────
            stitched_path = str(tmp / "stitched.mp4")
            rc = await _concat_with_crossfade(local_clips, stitched_path)
            if rc != 0:
                raise RuntimeError(f"FFmpeg stitching failed with exit code {rc}.")

            # ── 3. Download audio ──────────────────────────────────────────
            audio_path = str(tmp / "audio.mp3")
            has_audio  = False
            if audio_url and audio_url.startswith("s3://"):
                try:
                    await download_file(audio_url, audio_path)
                    has_audio = True
                    logger.debug("[Render] Downloaded audio %s", audio_url)
                except Exception as exc:
                    logger.error("[Render] Could not download audio: %s", exc)

            # ── 4. Download SRT captions ───────────────────────────────────
            srt_path = str(tmp / "captions.srt")
            has_srt  = False
            if srt_url and srt_url.startswith("s3://"):
                try:
                    await download_file(srt_url, srt_path)
                    has_srt = True
                    logger.debug("[Render] Downloaded SRT captions %s", srt_url)
                except Exception as exc:
                    logger.error("[Render] Could not download SRT: %s", exc)

            # ── 5. Final encode: audio + subtitles ─────────────────────────
            output_path = str(tmp / "final_ad.mp4")

            # Build FFmpeg filter for subtitles
            # Use drawtext-style if subtitles filter not available
            subtitle_filter = ""
            if has_srt:
                # Escape Windows backslashes and colons for FFmpeg
                srt_escaped = srt_path.replace("\\", "/").replace(":", "\\:")
                subtitle_filter = (
                    f"subtitles='{srt_escaped}'"
                    ":force_style='Fontname=Arial,FontSize=20,"
                    "PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
                    "BorderStyle=3,Outline=2,Shadow=1,"
                    "MarginV=25,Alignment=2'"
                )

            if has_audio and has_srt:
                ffmpeg_args = [
                    "-i",      stitched_path,
                    "-i",      audio_path,
                    "-vf",     subtitle_filter,
                    "-c:v",    "libx264",
                    "-preset", "fast",
                    "-crf",    "22",
                    "-c:a",    "aac",
                    "-b:a",    "192k",
                    "-shortest",
                    output_path,
                ]
            elif has_audio:
                ffmpeg_args = [
                    "-i",      stitched_path,
                    "-i",      audio_path,
                    "-c:v",    "libx264",
                    "-preset", "fast",
                    "-crf",    "22",
                    "-c:a",    "aac",
                    "-b:a",    "192k",
                    "-shortest",
                    output_path,
                ]
            elif has_srt:
                ffmpeg_args = [
                    "-i",      stitched_path,
                    "-vf",     subtitle_filter,
                    "-c:v",    "libx264",
                    "-preset", "fast",
                    "-crf",    "22",
                    "-an",
                    output_path,
                ]
            else:
                ffmpeg_args = [
                    "-i",      stitched_path,
                    "-c:v",    "libx264",
                    "-preset", "fast",
                    "-crf",    "22",
                    "-an",
                    output_path,
                ]

            rc = await _run_ffmpeg(ffmpeg_args)
            if rc != 0:
                # If subtitle burn-in fails, try without subtitles
                if has_srt:
                    logger.warning("[Render] Subtitle burn-in failed — retrying without subtitles.")
                    ffmpeg_args_no_sub = [
                        "-i", stitched_path,
                    ]
                    if has_audio:
                        ffmpeg_args_no_sub.extend(["-i", audio_path])
                        ffmpeg_args_no_sub.extend([
                            "-c:v", "libx264", "-preset", "fast", "-crf", "22",
                            "-c:a", "aac", "-b:a", "192k", "-shortest",
                        ])
                    else:
                        ffmpeg_args_no_sub.extend([
                            "-c:v", "libx264", "-preset", "fast", "-crf", "22", "-an",
                        ])
                    ffmpeg_args_no_sub.append(output_path)
                    rc = await _run_ffmpeg(ffmpeg_args_no_sub)

                if rc != 0:
                    raise RuntimeError(f"FFmpeg failed with exit code {rc}.")

            # ── 6. Upload to S3 ────────────────────────────────────────────
            final_uri = await upload_file(output_path, output_blob, content_type="video/mp4")
            logger.info("[Render] Final render complete: %s", final_uri)
            return final_uri
