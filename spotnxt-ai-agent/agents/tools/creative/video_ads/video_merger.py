import os
import re
import shutil
import subprocess
import tempfile
import boto3
from agents.config import agent_config

# Cross-platform temp directory for renders
RENDER_DIR = os.path.join(tempfile.gettempdir(), "spotnxt_renders")
os.makedirs(RENDER_DIR, exist_ok=True)

FFMPEG_PATH = r"C:\ffmpeg-8.1.2-essentials_build\bin\ffmpeg.exe"


def _sanitize_filename(name: str) -> str:
    """Remove special/unicode chars from filenames to avoid FFmpeg issues on Windows."""
    # Replace em-dashes, en-dashes, and other common unicode with hyphens
    name = name.replace('\u2014', '-').replace('\u2013', '-')
    # Keep only alphanumeric, hyphens, underscores, spaces
    name = re.sub(r'[^\w\s\-]', '', name)
    # Collapse multiple spaces/hyphens
    name = re.sub(r'[\s]+', '_', name.strip())
    return name


def _ffmpeg_concat(list_file_path: str, master_path: str):
    """Concatenate clips using FFmpeg (fastest, re-muxes without re-encoding)."""
    result = subprocess.run([
        FFMPEG_PATH, "-y", "-f", "concat", "-safe", "0",
        "-i", list_file_path, "-c", "copy", master_path
    ], capture_output=True, text=True)
    if result.returncode != 0:
        print(f"FFmpeg stderr: {result.stderr}")
        raise subprocess.CalledProcessError(result.returncode, 'ffmpeg')


def _binary_concat(clip_paths: list[str], master_path: str):
    """
    Fallback: raw binary concatenation of MP4 clips.
    Works when all clips share the same codec, resolution, and framerate
    (which is guaranteed since they all come from the same Veo config).
    """
    with open(master_path, "wb") as out_f:
        for clip in clip_paths:
            with open(clip, "rb") as in_f:
                shutil.copyfileobj(in_f, out_f)


def assemble_final_cut(clip_paths: list[str], ad_set_id: str) -> str:
    """Stitches scenes and uploads the master to AWS S3.
    
    Uses FFmpeg when available; otherwise falls back to binary concat.
    """
    print(f"🎞️ [Compositor] Merging {len(clip_paths)} clips into final master.")

    if not clip_paths:
        raise ValueError("No video clips were successfully generated to merge.")

    safe_id = _sanitize_filename(ad_set_id)
    master_path = os.path.join(RENDER_DIR, f"{safe_id}_master.mp4")
    has_ffmpeg = os.path.exists(FFMPEG_PATH)

    if has_ffmpeg:
        # --- FFmpeg path (preferred) ---
        list_file_path = os.path.join(RENDER_DIR, f"{safe_id}_concat_list.txt")
        with open(list_file_path, "w", encoding="utf-8") as f:
            for path in clip_paths:
                # Use forward slashes for FFmpeg compatibility on Windows
                safe_path = path.replace('\\', '/')
                f.write(f"file '{safe_path}'\n")

        print("🎬 Running FFmpeg concat...")
        try:
            _ffmpeg_concat(list_file_path, master_path)
            print(f"✅ Master video created via FFmpeg at {master_path}")
        except subprocess.CalledProcessError as e:
            print(f"❌ FFmpeg merge failed: {e}")
            raise ValueError("Failed to merge video clips using FFmpeg.")
    else:
        # --- Pure-Python fallback ---
        print("⚠️ FFmpeg not found — using binary concat fallback...")
        try:
            _binary_concat(clip_paths, master_path)
            print(f"✅ Master video created via binary concat at {master_path}")
        except Exception as e:
            print(f"❌ Binary concat failed: {e}")
            raise ValueError("Failed to merge video clips.")

    # Upload to AWS S3
    s3_client = boto3.client(
        's3',
        region_name=os.getenv("AWS_DEFAULT_REGION", "ap-south-1"),
        aws_access_key_id=os.getenv("AWS_ACCESS_KEY_ID"),
        aws_secret_access_key=os.getenv("AWS_SECRET_ACCESS_KEY")
    )
    bucket_name = os.getenv("S3_BUCKET_NAME", "agency-creative-assets-prod-v1")
    s3_key = f"creatives/{safe_id}_master.mp4"

    print(f"☁️ Uploading to S3 bucket ({bucket_name})...")
    s3_client.upload_file(
        master_path,
        bucket_name,
        s3_key,
        ExtraArgs={'ContentType': 'video/mp4'}
    )

    # Generate a presigned URL (7-day expiry) since the bucket isn't public
    final_url = s3_client.generate_presigned_url(
        'get_object',
        Params={'Bucket': bucket_name, 'Key': s3_key},
        ExpiresIn=604800  # 7 days in seconds
    )
    print(f"🔗 Presigned URL generated (valid for 7 days)")

    # Cleanup temp files (Optional, keeping them for debugging locally)
    # for path in clip_paths: os.remove(path)
    # os.remove(master_path)

    return final_url