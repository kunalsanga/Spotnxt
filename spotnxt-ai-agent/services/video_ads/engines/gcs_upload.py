"""services/video_ads/engines/gcs_upload.py

Google Cloud Storage upload helper for the video-ads pipeline.

Uploads local file bytes or in-memory content to GCS and returns the
public / signed URL. Used by image, video, audio and final render stages.

Production: ensure the service account running the app has
  roles/storage.objectAdmin on the target bucket.
"""

import logging
import os
from typing import Optional
from io import BytesIO

from google.cloud import storage
from config import settings

logger = logging.getLogger(__name__)

_client: Optional[storage.Client] = None


def _get_client() -> storage.Client:
    """Lazy-initialise the GCS client (reuse across requests)."""
    global _client
    if _client is None:
        _client = storage.Client()
    return _client


def _bucket() -> storage.Bucket:
    return _get_client().bucket(settings.VIDEO_ADS_GCS_BUCKET)


async def upload_bytes(
    data: bytes,
    destination_blob: str,
    content_type: str = "application/octet-stream",
) -> str:
    """Upload raw bytes to GCS and return the gs:// URI.

    Args:
        data:             Raw file bytes to upload.
        destination_blob: Path inside the bucket, e.g. ``workflow_id/audio/vo.mp3``.
        content_type:     MIME type of the content.
    Returns:
        ``gs://<bucket>/<destination_blob>`` URI string.
    """
    blob = _bucket().blob(destination_blob)
    blob.upload_from_file(BytesIO(data), content_type=content_type)
    uri = f"gs://{settings.VIDEO_ADS_GCS_BUCKET}/{destination_blob}"
    logger.info("✅ Uploaded to %s", uri)
    return uri


async def upload_file(
    local_path: str,
    destination_blob: str,
    content_type: str = "application/octet-stream",
) -> str:
    """Upload a local file to GCS and return the gs:// URI."""
    blob = _bucket().blob(destination_blob)
    blob.upload_from_filename(local_path, content_type=content_type)
    uri = f"gs://{settings.VIDEO_ADS_GCS_BUCKET}/{destination_blob}"
    logger.info("✅ Uploaded %s → %s", local_path, uri)
    return uri


def public_url(blob_path: str) -> str:
    """Return the public HTTPS URL for a blob (bucket must be public)."""
    return f"https://storage.googleapis.com/{settings.VIDEO_ADS_GCS_BUCKET}/{blob_path}"
