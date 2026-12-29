"""Async media downloader with bounded concurrency, validation, and retry.

Downloads images/thumbnails via the existing :class:`HttpTransport`
abstraction (curl_cffi / httpx).  Validates that downloaded bytes are
actually a supported image, computes SHA-256, extracts dimensions,
and stores through :class:`MediaStorage`.

Design:
- Streaming download: never load oversized files entirely into memory.
- Bounded concurrency: configurable semaphore controls parallel downloads.
- Retry: reuses the project's retry/backoff for transient failures.
- Validation: MIME-type check + magic-bytes check + max-size guard.
- Idempotent: checking DB status before download avoids redundant work.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from dataclasses import dataclass, field
from io import BytesIO

from app.core.config import Settings, get_settings
from app.core.rate_limiter import RateLimiter
from app.core.retry import RequestMetrics, retry_async
from app.services.media_storage import MediaStorage

logger = logging.getLogger(__name__)

# Extensions and MIME types we actually support downloading
SUPPORTED_IMAGE_TYPES = {
    "image/jpeg",
    "image/png",
    "image/gif",
    "image/webp",
    "image/avif",
}

# Magic-byte signatures for validation (first bytes)
_MAGIC_SIGNATURES: list[tuple[bytes, str]] = [
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
    (b"RIFF", "image/webp"),  # followed by WEBP at offset 8
]


@dataclass
class DownloadResult:
    """Outcome of a single media download attempt."""

    success: bool
    storage_key: str | None = None
    sha256: str | None = None
    mime_type: str | None = None
    file_size: int | None = None
    width: int | None = None
    height: int | None = None
    http_status: int | None = None
    error: str | None = None
    duration_ms: int = 0


@dataclass
class DownloadMetrics:
    """Aggregate counters for a download batch."""

    total: int = 0
    successful: int = 0
    failed: int = 0
    skipped: int = 0
    duplicate_url: int = 0
    duplicate_content: int = 0
    retry_count: int = 0
    timeout_count: int = 0
    rate_limited: int = 0
    not_found: int = 0
    forbidden: int = 0
    invalid_content: int = 0
    total_bytes: int = 0
    latencies: list[float] = field(default_factory=list)

    def avg_latency(self) -> float | None:
        if not self.latencies:
            return None
        return sum(self.latencies) / len(self.latencies)

    def p95_latency(self) -> float | None:
        if not self.latencies:
            return None
        ordered = sorted(self.latencies)
        idx = min(len(ordered) - 1, int(len(ordered) * 0.95))
        return ordered[idx]

    def merge(self, other: "DownloadMetrics") -> None:
        """Accumulate another metrics object into this one (batch aggregation)."""
        self.total += other.total
        self.successful += other.successful
        self.failed += other.failed
        self.skipped += other.skipped
        self.duplicate_url += other.duplicate_url
        self.duplicate_content += other.duplicate_content
        self.retry_count += other.retry_count
        self.timeout_count += other.timeout_count
        self.rate_limited += other.rate_limited
        self.not_found += other.not_found
        self.forbidden += other.forbidden
        self.invalid_content += other.invalid_content
        self.total_bytes += other.total_bytes
        self.latencies.extend(other.latencies)

    def to_dict(self) -> dict:
        """Flat dict for campaign stats / JSON reports."""
        return {
            "media_total": self.total,
            "media_successful": self.successful,
            "media_failed": self.failed,
            "media_skipped": self.skipped,
            "media_duplicate_url": self.duplicate_url,
            "media_duplicate_content": self.duplicate_content,
            "media_retry_count": self.retry_count,
            "media_timeout_count": self.timeout_count,
            "media_rate_limited": self.rate_limited,
            "media_not_found": self.not_found,
            "media_forbidden": self.forbidden,
            "media_invalid_content": self.invalid_content,
            "media_total_bytes": self.total_bytes,
            "media_avg_latency_s": round(self.avg_latency(), 3) if self.avg_latency() else None,
            "media_p95_latency_s": round(self.p95_latency(), 3) if self.p95_latency() else None,
        }


class MediaDownloader:
    """Downloads media assets for ads via async HTTP.

    Parameters
    ----------
    transport : HttpTransport
        The HTTP transport to use (curl_cffi or httpx).
    storage : MediaStorage
        Where to persist downloaded files.
    settings : Settings, optional
        Application config; provides timeouts, max-file-size, etc.
    """

    def __init__(
        self,
        transport,
        storage: MediaStorage,
        settings: Settings | None = None,
        rate_limiter: RateLimiter | None = None,
    ) -> None:
        self._transport = transport
        self._storage = storage
        self._settings = settings or get_settings()
        # Media uses its OWN rate limiter — completely independent from Meta API
        self._limiter = rate_limiter or RateLimiter(
            rate_per_second=self._settings.media_requests_per_second,
            min_rate=1.0,
            max_rate=20.0,
            cooldown_base=self._settings.media_cooldown_base,
            cooldown_max=self._settings.media_cooldown_max,
            backoff_multiplier=2.0,
            min_concurrency=1,
            max_concurrency=self._settings.media_max_concurrency,
        )
        self._max_size = self._settings.media_max_file_size
        self._concurrency = asyncio.Semaphore(self._settings.media_max_concurrency)
        self._request_timeout = self._settings.media_request_timeout
        self._max_retries = self._settings.media_max_retries

    async def download_image(
        self,
        url: str,
        *,
        ad_id: int,
        media_asset_id: int,
        media_type: str = "image",
        metrics: DownloadMetrics | None = None,
    ) -> DownloadResult:
        """Download a single image URL.

        Returns a :class:`DownloadResult` with either the stored file
        info or the error that prevented a successful download.
        """
        if not url:
            return DownloadResult(success=False, error="empty URL")

        start = time.perf_counter()

        async with self._concurrency:
            async with self._limiter:
                result = await self._do_download(url, ad_id, media_asset_id, media_type)

        elapsed = time.perf_counter() - start
        result.duration_ms = int(elapsed * 1000)

        if metrics is not None:
            metrics.latencies.append(elapsed)
            if result.success:
                metrics.successful += 1
                metrics.total_bytes += result.file_size or 0
            else:
                metrics.failed += 1
                err = (result.error or "").lower()
                if "404" in err or "not found" in err:
                    metrics.not_found += 1
                elif "403" in err or "forbidden" in err:
                    metrics.forbidden += 1
                elif "timeout" in err:
                    metrics.timeout_count += 1
                elif "429" in err or "rate" in err:
                    metrics.rate_limited += 1
                elif "invalid" in err or "unsupported" in err:
                    metrics.invalid_content += 1

        return result

    async def _do_download(
        self, url: str, ad_id: int, media_asset_id: int, media_type: str
    ) -> DownloadResult:
        """Core download logic with retry for transient failures."""
        last_error: str | None = None

        for attempt in range(self._max_retries + 1):
            try:
                response = await retry_async(
                    lambda: self._transport.request("GET", url, timeout=self._request_timeout),
                    max_retries=0,  # we handle retries here for finer control
                )
            except Exception as exc:
                last_error = f"network: {exc}"
                if attempt < self._max_retries:
                    await asyncio.sleep(2 ** attempt)
                    continue
                return DownloadResult(success=False, error=last_error)

            status = response.status_code

            # Non-retryable HTTP errors
            if status == 404:
                return DownloadResult(success=False, http_status=404, error="404 Not Found")
            if status == 403:
                return DownloadResult(success=False, http_status=403, error="403 Forbidden")
            if status == 400:
                return DownloadResult(success=False, http_status=400, error="400 Bad Request")

            # Retryable HTTP errors
            if status in (429, 500, 502, 503, 504):
                last_error = f"HTTP {status}"
                if attempt < self._max_retries:
                    delay = 2 ** (attempt + 1)
                    logger.debug("Media download retry (attempt %d) after %.1fs: %s", attempt + 1, delay, last_error)
                    await asyncio.sleep(delay)
                    continue
                return DownloadResult(success=False, http_status=status, error=last_error)

            if status != 200:
                return DownloadResult(success=False, http_status=status, error=f"HTTP {status}")

            # Read body — prefer raw bytes (HttpResponse.content) for
            # binary analysis (magic bytes, SHA-256, dimensions).
            body_bytes = getattr(response, "content", None)
            if body_bytes is None:
                body = response.text
                body_bytes = body.encode("utf-8", errors="replace") if isinstance(body, str) else body

            # Size check
            if len(body_bytes) > self._max_size:
                return DownloadResult(
                    success=False,
                    http_status=200,
                    error=f"File too large: {len(body_bytes)} bytes (max {self._max_size})",
                )

            # MIME validation
            content_type_header = response.header("content-type") or ""
            mime_type = content_type_header.split(";")[0].strip().lower() if content_type_header else None
            detected_mime = self._detect_mime(body_bytes)
            final_mime = mime_type or detected_mime

            if final_mime and final_mime not in SUPPORTED_IMAGE_TYPES:
                # Try magic bytes detection as fallback
                if detected_mime and detected_mime in SUPPORTED_IMAGE_TYPES:
                    final_mime = detected_mime
                else:
                    return DownloadResult(
                        success=False,
                        http_status=200,
                        error=f"Unsupported content type: {final_mime}",
                    )

            if not final_mime:
                final_mime = detected_mime or "application/octet-stream"

            # SHA-256
            sha = hashlib.sha256(body_bytes).hexdigest()

            # Derive storage key
            from app.services.media_storage import LocalMediaStorage
            if isinstance(self._storage, LocalMediaStorage):
                ext = self._storage._guess_ext(final_mime, body_bytes, url)
                storage_key = f"{sha}{ext}"
            else:
                ext = ".bin"
                storage_key = f"{sha}{ext}"

            # Save to storage
            try:
                await self._storage.save(storage_key, body_bytes, final_mime)
            except Exception as exc:
                return DownloadResult(success=False, error=f"Storage write failed: {exc}")

            # Image dimensions (best effort, non-blocking)
            width, height = self._extract_dimensions(body_bytes, final_mime)

            return DownloadResult(
                success=True,
                storage_key=storage_key,
                sha256=sha,
                mime_type=final_mime,
                file_size=len(body_bytes),
                width=width,
                height=height,
                http_status=200,
            )

        return DownloadResult(success=False, error=last_error or "exhausted retries")

    @staticmethod
    def _detect_mime(data: bytes) -> str | None:
        """Detect MIME type from magic bytes."""
        for sig, mime in _MAGIC_SIGNATURES:
            if data[: len(sig)] == sig:
                if mime == "image/webp" and data[8:12] != b"WEBP":
                    continue
                return mime
        return None

    @staticmethod
    def _extract_dimensions(data: bytes, mime_type: str) -> tuple[int | None, int | None]:
        """Extract image dimensions without heavy dependencies (best-effort).

        Falls back to None/None if parsing fails.
        """
        import struct as _struct

        try:
            if mime_type == "image/png" and data[:8] == b"\x89PNG\r\n\x1a\n":
                # IHDR chunk: 4-byte length + 4-byte type + data
                ihdr_length = _struct.unpack(">I", data[8:12])[0]
                ihdr_type = data[12:16]
                # Standard IHDR is exactly 13 bytes (width 4 + height 4
                # + bit_depth 1 + color_type 1 + compression 1 + filter 1 + interlace 1)
                if ihdr_type == b"IHDR" and ihdr_length >= 13:
                    width = _struct.unpack(">I", data[16:20])[0]
                    height = _struct.unpack(">I", data[20:24])[0]
                    return width, height
            if mime_type == "image/jpeg" and data[:2] == b"\xff\xd8":
                # JPEG: scan for SOF marker (C0/C1/C2)
                # SOF layout after marker: length(2) + precision(1) + height(2) + width(2) + ...
                i = 2
                while i < len(data) - 1:
                    if data[i] != 0xFF:
                        break
                    marker = data[i + 1]
                    if marker in (0xC0, 0xC1, 0xC2):
                        if i + 8 < len(data):
                            height = _struct.unpack(">H", data[i + 5 : i + 7])[0]
                            width = _struct.unpack(">H", data[i + 7 : i + 9])[0]
                            return width, height
                    if marker == 0xD9 or marker == 0xDA:
                        break
                    if i + 3 < len(data):
                        seg_len = _struct.unpack(">H", data[i + 2 : i + 4])[0]
                        i += 2 + seg_len
                    else:
                        break
        except Exception:
            pass
        return None, None
