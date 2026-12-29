import logging
import os
import boto3
import httpx
import asyncio
import uuid
from urllib.parse import urlparse
from typing import Tuple, Optional
from pydantic import HttpUrl
from botocore.exceptions import NoCredentialsError

from models.meta.creative_asset import AssetType

logger = logging.getLogger(__name__)

# --- CONFIGURATION ---
# We default to the values you just verified working
AWS_ACCESS_KEY = os.getenv("AWS_ACCESS_KEY_ID")
AWS_SECRET_KEY = os.getenv("AWS_SECRET_ACCESS_KEY")
AWS_REGION = os.getenv("AWS_DEFAULT_REGION", "ap-south-1")
S3_BUCKET_NAME = os.getenv("S3_BUCKET_NAME", "agency-creative-assets-prod-v1")

# Initialize S3 Client
s3_client = boto3.client(
    's3',
    aws_access_key_id=AWS_ACCESS_KEY,
    aws_secret_access_key=AWS_SECRET_KEY,
    region_name=AWS_REGION
)

async def store_asset_from_meta_url(
    meta_hosted_url: str, 
    creative_id: str,
    asset_type_hint: Optional[str] = None
) -> Tuple[str, AssetType]:
    """
    1. Downloads asset from Meta (async).
    2. Uploads to S3 (async wrapper).
    3. Returns the new S3 URL and detected AssetType.
    
    Args:
        asset_type_hint: Optional hint - "video" or "image". When provided
                         (e.g. from the creative's video_url vs image_url field),
                         this is used directly instead of guessing from the URL.
    """
    # Ensure URL is string
    url_str = str(meta_hosted_url)
    
    logger.info(f"[S3_STORAGE] Starting processing for creative {creative_id}...")
    logger.info(f"[S3_STORAGE]   URL: {url_str[:100]}...")
    logger.info(f"[S3_STORAGE]   Asset type hint from caller: {asset_type_hint or 'NONE (will guess)'}")

    try:
        # 1. Download from Meta (Non-blocking)
        async with httpx.AsyncClient(timeout=60.0) as client:
            logger.debug(f"Downloading from Meta: {url_str}")
            response = await client.get(url_str, follow_redirects=True)
            response.raise_for_status()
            file_content = response.content
            content_type = response.headers.get("content-type", "")
            logger.info(f"[S3_STORAGE]   HTTP Content-Type: {content_type}")

        # 2. Determine Asset Type & Extension
        # Priority: caller hint > HTTP Content-Type > URL guessing
        asset_type, extension = _determine_asset_type(
            url_str, 
            asset_type_hint=asset_type_hint,
            content_type=content_type
        )
        logger.info(f"[S3_STORAGE]   Resolved asset type: {asset_type}, extension: {extension}")
    
        # 3. Generate a unique S3 Key (path)
        # Structure: creatives/video/12345/uuid.mp4
        file_name = f"{uuid.uuid4()}{extension}"
        s3_key = f"creatives/{asset_type.lower()}/{creative_id}/{file_name}"

        # 4. Upload to S3 (Blocking I/O wrapped in thread)
        logger.debug(f"Uploading to S3 bucket: {S3_BUCKET_NAME} key: {s3_key}")
        
        await asyncio.to_thread(
            _upload_sync, 
            file_content, 
            s3_key, 
            "public-read" # Keeps the file accessible via URL
        )

        # 5. Construct the Final S3 URL
        final_storage_url = f"https://{S3_BUCKET_NAME}.s3.{AWS_REGION}.amazonaws.com/{s3_key}"
        
        logger.info(f"[S3_STORAGE] ✅ Success. Type={asset_type}, URL: {final_storage_url}")
        return final_storage_url, asset_type

    except Exception as e:
        logger.error(f"[S3_STORAGE] Failed to process asset {creative_id}: {str(e)}")
        raise e

async def store_raw_video_bytes(
    video_bytes: bytes, 
    creative_id: str,
    extension: str = ".mp4"
) -> Tuple[str, AssetType]:
    """
    Directly uploads raw video bytes (e.g. generated from Vertex AI Veo) to S3.
    """
    logger.info(f"[S3_STORAGE] Starting raw bytes upload for creative {creative_id}...")
    
    try:
        # Generate a unique S3 Key
        file_name = f"{uuid.uuid4()}{extension}"
        s3_key = f"creatives/video/{creative_id}/{file_name}"

        # Upload to S3 (Blocking I/O wrapped in thread)
        logger.debug(f"Uploading raw bytes to S3 bucket: {S3_BUCKET_NAME} key: {s3_key}")
        
        await asyncio.to_thread(
            _upload_sync, 
            video_bytes, 
            s3_key, 
            "public-read"
        )

        # Construct the Final S3 URL
        final_storage_url = f"https://{S3_BUCKET_NAME}.s3.{AWS_REGION}.amazonaws.com/{s3_key}"
        
        logger.info(f"[S3_STORAGE] ✅ Success storing raw bytes. URL: {final_storage_url}")
        return final_storage_url, AssetType.VIDEO

    except Exception as e:
        logger.error(f"[S3_STORAGE] Failed to store raw video bytes for {creative_id}: {str(e)}")
        raise e


def _upload_sync(content: bytes, key: str, acl: Optional[str] = None):
    """Sync wrapper for boto3 upload with fallback if ACL is denied."""
    kwargs = {
        "Bucket": S3_BUCKET_NAME,
        "Key": key,
        "Body": content,
        "ContentType": _guess_content_type(key)
    }
    if acl:
        kwargs["ACL"] = acl

    try:
        s3_client.put_object(**kwargs)
    except s3_client.exceptions.ClientError as e:
        error_code = e.response.get('Error', {}).get('Code')
        # If it's an AccessDenied error AND we were trying to set an ACL,
        # it's likely a missing s3:PutObjectAcl permission.
        if error_code == 'AccessDenied' and acl:
            logger.warning(
                f"⚠️ [S3_STORAGE] Access Denied while setting ACL='{acl}'. "
                "Retrying upload without ACL. The object will be private unless the bucket has a public policy."
            )
            if "ACL" in kwargs:
                del kwargs["ACL"]
            try:
                s3_client.put_object(**kwargs)
                return
            except Exception as retry_e:
                logger.error(f"❌ [S3_STORAGE] Retry failed even without ACL: {str(retry_e)}")
                raise retry_e
        
        if error_code == 'AccessDenied':
            logger.error(
                f"❌ [S3_STORAGE] Access Denied while uploading to {S3_BUCKET_NAME}. "
                f"Bucket: {S3_BUCKET_NAME}, Key: {key}. "
                "CRITICAL: The IAM Role lacks 's3:PutObject' permission."
            )
        raise e
    except Exception as e:
        logger.error(f"[S3_STORAGE] Unexpected S3 error: {str(e)}")
        raise e

def _determine_asset_type(
    url: str, 
    asset_type_hint: Optional[str] = None,
    content_type: str = ""
) -> Tuple[AssetType, str]:
    """
    Determines asset type using a priority chain:
    1. Caller hint (most reliable — based on which Meta API field the URL came from)
    2. HTTP Content-Type header (reliable — set by Meta's CDN)
    3. URL parsing (least reliable — Meta CDN URLs often lack extensions)
    """
    lower_url = url.lower()
    path = urlparse(url).path
    ext = os.path.splitext(path)[1]  # e.g., .jpg

    # --- Priority 1: Caller hint (from video_url vs image_url field) ---
    if asset_type_hint:
        hint_lower = asset_type_hint.lower()
        if hint_lower == "video":
            return AssetType.VIDEO, ext or ".mp4"
        elif hint_lower == "image":
            return AssetType.IMAGE, ext or ".jpg"

    # --- Priority 2: HTTP Content-Type header ---
    if content_type:
        ct_lower = content_type.lower()
        if "video" in ct_lower:
            # Extract extension from content-type if URL has none
            if not ext:
                if "mp4" in ct_lower: ext = ".mp4"
                elif "webm" in ct_lower: ext = ".webm"
                elif "mov" in ct_lower: ext = ".mov"
                else: ext = ".mp4"  # default video extension
            return AssetType.VIDEO, ext
        elif "image" in ct_lower:
            if not ext:
                if "png" in ct_lower: ext = ".png"
                elif "webp" in ct_lower: ext = ".webp"
                else: ext = ".jpg"
            return AssetType.IMAGE, ext

    # --- Priority 3: URL-based guessing (fallback) ---
    if not ext:
        if "video" in lower_url: ext = ".mp4"
        else: ext = ".jpg"

    video_extensions = [".mp4", ".mov", ".avi", ".webm", ".mkv", ".m4v"]
    if ext.lower() in video_extensions or "video" in lower_url:
        return AssetType.VIDEO, ext
    elif any(x in ext.lower() for x in [".jpg", ".jpeg", ".png", ".webp", ".gif"]):
        return AssetType.IMAGE, ext
    else:
        return AssetType.IMAGE, ext

def _guess_content_type(key: str) -> str:
    if key.endswith(".mp4"): return "video/mp4"
    if key.endswith((".jpg", ".jpeg")): return "image/jpeg"
    if key.endswith(".png"): return "image/png"
    return "application/octet-stream"

def generate_presigned_url(url: str, expiration: int = 3600) -> str:
    """Generate a presigned URL for an HTTPS S3 URL."""
    if not url:
        return url
    if "amazonaws.com/" in url:
        key = url.split("amazonaws.com/")[1]
        # Strip any existing query params if it's already presigned
        key = key.split("?")[0]
        try:
            return s3_client.generate_presigned_url(
                'get_object',
                Params={'Bucket': S3_BUCKET_NAME, 'Key': key},
                ExpiresIn=expiration
            )
        except Exception as e:
            logger.error(f"Failed to generate presigned URL for {url}: {e}")
            return url
    return url

async def download_asset_bytes_from_url(url: str) -> bytes:
    """Download an asset as bytes. If it's a private S3 URL, use boto3 to securely fetch it."""
    url_str = str(url)
    
    if "amazonaws.com" in url_str:
        logger.info(f"Downloading from S3 via boto3: {url_str}")
        try:
            parsed = urlparse(url_str)
            bucket_name = parsed.netloc.split('.')[0]
            object_key = parsed.path.lstrip('/')
            
            def _fetch_s3():
                response = s3_client.get_object(Bucket=bucket_name, Key=object_key)
                return response['Body'].read()
                
            return await asyncio.to_thread(_fetch_s3)
        except Exception as e:
            logger.error(f"S3 download failed for {url_str}: {e}")
            # Fall through to HTTP fetch attempt if boto3 fails
            
    # Standard HTTP fetch
    logger.info(f"Downloading via httpx: {url_str}")
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(url_str, follow_redirects=True)
        resp.raise_for_status()
        return resp.content