"""services/video_ads/engines/s3_upload.py

Amazon S3 upload helper for the video-ads pipeline.

Drop-in replacement for gcs_upload.py — same function signatures,
but uploads to the existing S3 bucket already configured in .env.

AWS credentials are already set:
    AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_DEFAULT_REGION, S3_BUCKET_NAME

URL format returned: s3://<bucket>/<blob>  (used internally between stages)
Public HTTPS URL:    https://<bucket>.s3.<region>.amazonaws.com/<blob>
"""

import asyncio
import logging
import os
from io import BytesIO
from typing import Optional

import boto3
from botocore.exceptions import BotoCoreError, ClientError

logger = logging.getLogger(__name__)

# ── Config — reuse the same vars already in .env for the rest of the project ──
AWS_ACCESS_KEY  = os.getenv("AWS_ACCESS_KEY_ID")
AWS_SECRET_KEY  = os.getenv("AWS_SECRET_ACCESS_KEY")
AWS_REGION      = os.getenv("AWS_DEFAULT_REGION", "ap-south-1")
# Use a dedicated sub-path inside the existing bucket for video-ads assets
S3_BUCKET       = os.getenv("S3_BUCKET_NAME", "agency-creative-assets-prod-v1")
S3_PREFIX       = "video-ads"   # all video-ads blobs are stored under this prefix

_client: Optional[object] = None


def _get_client():
    """Lazy-initialise the boto3 S3 client (reuse across requests)."""
    global _client
    if _client is None:
        _client = boto3.client(
            "s3",
            aws_access_key_id=AWS_ACCESS_KEY,
            aws_secret_access_key=AWS_SECRET_KEY,
            region_name=AWS_REGION,
        )
    return _client


def _full_key(destination_blob: str) -> str:
    """Prepend the video-ads prefix to the blob path."""
    return f"{S3_PREFIX}/{destination_blob}"


def _s3_uri(destination_blob: str) -> str:
    return f"s3://{S3_BUCKET}/{_full_key(destination_blob)}"


def public_url(blob_path: str) -> str:
    """Return the public HTTPS URL for an S3 object."""
    return f"https://{S3_BUCKET}.s3.{AWS_REGION}.amazonaws.com/{_full_key(blob_path)}"


def generate_presigned_url(s3_uri: str, expiration=3600) -> str:
    """Generate a presigned URL to share a private S3 object securely.
    Useful for the frontend to play the video natively.
    """
    if not s3_uri.startswith("s3://"):
        return s3_uri
        
    path = s3_uri[len("s3://"):]
    _, _, key = path.partition("/")
    
    return _get_client().generate_presigned_url(
        'get_object',
        Params={'Bucket': S3_BUCKET, 'Key': key},
        ExpiresIn=expiration
    )

# ── Sync upload helpers (run in thread via asyncio.to_thread) ─────────────────

def _upload_bytes_sync(data: bytes, key: str, content_type: str) -> None:
    _get_client().put_object(
        Bucket=S3_BUCKET,
        Key=key,
        Body=data,
        ContentType=content_type,
    )


def _upload_file_sync(local_path: str, key: str, content_type: str) -> None:
    _get_client().upload_file(
        Filename=local_path,
        Bucket=S3_BUCKET,
        Key=key,
        ExtraArgs={"ContentType": content_type},
    )


def _download_file_sync(key: str, dest_path: str) -> None:
    _get_client().download_file(
        Bucket=S3_BUCKET,
        Key=key,
        Filename=dest_path,
    )


# ── Public async API (mirrors gcs_upload.py exactly) ─────────────────────────

async def upload_bytes(
    data: bytes,
    destination_blob: str,
    content_type: str = "application/octet-stream",
) -> str:
    """Upload raw bytes to S3 and return the s3:// URI.

    Args:
        data:             Raw file bytes.
        destination_blob: Path inside the bucket prefix, e.g. ``workflow_id/audio/vo.mp3``.
        content_type:     MIME type.
    Returns:
        ``s3://<bucket>/video-ads/<destination_blob>`` URI string.
    """
    key = _full_key(destination_blob)
    await asyncio.to_thread(_upload_bytes_sync, data, key, content_type)
    uri = _s3_uri(destination_blob)
    logger.info("[S3] Uploaded bytes -> %s", uri)
    return uri


async def upload_file(
    local_path: str,
    destination_blob: str,
    content_type: str = "application/octet-stream",
) -> str:
    """Upload a local file to S3 and return the s3:// URI."""
    key = _full_key(destination_blob)
    await asyncio.to_thread(_upload_file_sync, local_path, key, content_type)
    uri = _s3_uri(destination_blob)
    logger.info("[S3] Uploaded file %s -> %s", local_path, uri)
    return uri


async def download_file(s3_uri: str, dest_path: str) -> None:
    """Download an s3:// URI to a local path.

    Handles URIs in the form:
        s3://bucket/video-ads/workflow_id/clips/scene_01.mp4
    """
    if not s3_uri.startswith("s3://"):
        raise ValueError(f"Not an S3 URI: {s3_uri}")
    # Strip the bucket prefix
    path = s3_uri[len("s3://"):]
    _, _, key = path.partition("/")  # key is everything after the bucket name
    await asyncio.to_thread(_download_file_sync, key, dest_path)
    logger.debug("[S3] Downloaded %s -> %s", s3_uri, dest_path)
