"""Unit tests for MediaDownloader."""
from __future__ import annotations

import asyncio
import hashlib
import struct
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.config import Settings
from app.core.retry import RequestMetrics
from app.services.media_downloader import DownloadMetrics, DownloadResult, MediaDownloader
from app.services.media_storage import LocalMediaStorage

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_png(width: int = 100, height: int = 80) -> bytes:
    """Create a minimal valid PNG with the given dimensions."""
    import zlib
    # IHDR data: width(4) + height(4) + bit_depth(1) + color_type(1) + compression(1) + filter(1) + interlace(1) = 13 bytes
    ihdr_data = struct.pack(">II", width, height) + b"\x08\x02\x00\x00\x00"
    ihdr_crc = zlib.crc32(b"IHDR" + ihdr_data) & 0xFFFFFFFF
    ihdr = struct.pack(">I", 13) + b"IHDR" + ihdr_data + struct.pack(">I", ihdr_crc)

    idat_data = b"\x00" + b"\x80" * (width * 3)  # uncompressed scanlines
    idat_crc = zlib.crc32(b"IDAT" + idat_data) & 0xFFFFFFFF
    idat = struct.pack(">I", len(idat_data)) + b"IDAT" + idat_data + struct.pack(">I", idat_crc)

    iend_crc = zlib.crc32(b"IEND") & 0xFFFFFFFF
    iend = struct.pack(">I", 0) + b"IEND" + struct.pack(">I", iend_crc)

    return b"\x89PNG\r\n\x1a\n" + ihdr + idat + iend


def _crc32(data: bytes) -> int:
    import zlib
    return zlib.crc32(data) & 0xFFFFFFFF


def _make_jpeg(width: int = 100, height: int = 80) -> bytes:
    """Create a minimal JPEG-like structure for dimension parsing tests."""
    # SOF0 frame header (10 bytes): length(2) + precision(1) + height(2) + width(2) + num_components(1) + component descriptors (3*3=9, but we need just enough)
    # The full SOF0 segment must have length >= 10 to read width/height
    sof_data = struct.pack(">BHHB", 8, height, width, 1) + b"\x01\x11\x00"  # 1 component, 1x1 sampling, quant table 0
    sof = b"\xff\xc0" + struct.pack(">H", 2 + len(sof_data)) + sof_data
    # APP0 marker (minimal JFIF) so the parser can skip it
    app0_data = b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    app0 = b"\xff\xe0" + struct.pack(">H", 2 + len(app0_data)) + app0_data
    return b"\xff\xd8" + app0 + sof + b"\xff\xd9"


def _make_response(status_code: int, content: bytes = b"", content_type: str = "image/png") -> MagicMock:
    """Create a mock HttpResponse."""
    resp = MagicMock()
    resp.status_code = status_code
    resp.text = content.decode("latin-1")
    resp.headers = {"content-type": content_type}
    # content must be a real attribute (not a MagicMock auto-attr)
    # so downloader uses raw bytes for SHA-256 / magic-byte checks.
    type(resp).content = property(lambda self: content)
    resp.header = lambda name: resp.headers.get(name.lower())
    return resp


def _make_transport(responses: list[MagicMock]) -> AsyncMock:
    """Create a mock transport that returns responses in sequence."""
    transport = AsyncMock()
    transport.request = AsyncMock(side_effect=responses)
    transport.close = AsyncMock()
    return transport


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        database_url="sqlite+aiosqlite:///:memory:",
        media_max_concurrency=2,
        media_max_file_size=1024 * 1024,  # 1 MB
        media_request_timeout=5.0,
        media_storage_dir=str(tmp_path / "media"),
        max_retries=1,
    )


@pytest.fixture
def storage(tmp_path: Path) -> LocalMediaStorage:
    return LocalMediaStorage(base_dir=str(tmp_path / "media"))


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestMediaDownloader:
    """Download success and failure modes."""

    @pytest.mark.asyncio
    async def test_successful_image_download(self, storage: LocalMediaStorage, settings: Settings) -> None:
        png_data = _make_png(120, 90)
        transport = _make_transport([_make_response(200, png_data, "image/png")])
        downloader = MediaDownloader(transport, storage, settings)
        metrics = DownloadMetrics()

        result = await downloader.download_image(
            "https://example.com/img.png",
            ad_id=1,
            media_asset_id=1,
            metrics=metrics,
        )

        assert result.success is True
        assert result.sha256 == hashlib.sha256(png_data).hexdigest()
        assert result.file_size == len(png_data)
        assert result.mime_type == "image/png"
        assert result.width == 120
        assert result.height == 90
        assert result.storage_key is not None
        assert metrics.successful == 1

    @pytest.mark.asyncio
    async def test_jpeg_dimension_extraction(self, storage: LocalMediaStorage, settings: Settings) -> None:
        jpeg_data = _make_jpeg(200, 150)
        transport = _make_transport([_make_response(200, jpeg_data, "image/jpeg")])
        downloader = MediaDownloader(transport, storage, settings)

        result = await downloader.download_image(
            "https://example.com/photo.jpg",
            ad_id=2,
            media_asset_id=2,
        )

        assert result.success is True
        assert result.width == 200
        assert result.height == 150

    @pytest.mark.asyncio
    async def test_404_not_found(self, storage: LocalMediaStorage, settings: Settings) -> None:
        transport = _make_transport([_make_response(404)])
        downloader = MediaDownloader(transport, storage, settings)
        metrics = DownloadMetrics()

        result = await downloader.download_image(
            "https://example.com/missing.png",
            ad_id=3,
            media_asset_id=3,
            metrics=metrics,
        )

        assert result.success is False
        assert result.http_status == 404
        assert "404" in (result.error or "")
        assert metrics.not_found == 1
        assert metrics.failed == 1

    @pytest.mark.asyncio
    async def test_403_forbidden(self, storage: LocalMediaStorage, settings: Settings) -> None:
        transport = _make_transport([_make_response(403)])
        downloader = MediaDownloader(transport, storage, settings)
        metrics = DownloadMetrics()

        result = await downloader.download_image(
            "https://example.com/forbidden.png",
            ad_id=4,
            media_asset_id=4,
            metrics=metrics,
        )

        assert result.success is False
        assert result.http_status == 403
        assert metrics.forbidden == 1

    @pytest.mark.asyncio
    async def test_429_retry_then_succeed(self, storage: LocalMediaStorage, settings: Settings) -> None:
        png_data = _make_png()
        transport = _make_transport([
            _make_response(429),
            _make_response(200, png_data, "image/png"),
        ])
        downloader = MediaDownloader(transport, storage, settings)

        result = await downloader.download_image(
            "https://example.com/rate-limited.png",
            ad_id=5,
            media_asset_id=5,
        )

        assert result.success is True
        assert transport.request.call_count == 2

    @pytest.mark.asyncio
    async def test_500_retry_then_succeed(self, storage: LocalMediaStorage, settings: Settings) -> None:
        png_data = _make_png()
        transport = _make_transport([
            _make_response(500),
            _make_response(200, png_data, "image/png"),
        ])
        downloader = MediaDownloader(transport, storage, settings)

        result = await downloader.download_image(
            "https://example.com/server-error.png",
            ad_id=6,
            media_asset_id=6,
        )

        assert result.success is True

    @pytest.mark.asyncio
    async def test_timeout_retry_then_succeed(self, storage: LocalMediaStorage, settings: Settings) -> None:
        import httpx
        png_data = _make_png()
        transport = AsyncMock()
        transport.request = AsyncMock(
            side_effect=[
                httpx.TimeoutException("timeout"),
                _make_response(200, png_data, "image/png"),
            ]
        )
        transport.close = AsyncMock()
        downloader = MediaDownloader(transport, storage, settings)

        result = await downloader.download_image(
            "https://example.com/slow.png",
            ad_id=7,
            media_asset_id=7,
        )

        assert result.success is True

    @pytest.mark.asyncio
    async def test_invalid_content_type(self, storage: LocalMediaStorage, settings: Settings) -> None:
        transport = _make_transport([_make_response(200, b"not an image", "text/plain")])
        downloader = MediaDownloader(transport, storage, settings)
        metrics = DownloadMetrics()

        result = await downloader.download_image(
            "https://example.com/text.txt",
            ad_id=8,
            media_asset_id=8,
            metrics=metrics,
        )

        assert result.success is False
        assert "Unsupported" in (result.error or "")
        assert metrics.invalid_content == 1

    @pytest.mark.asyncio
    async def test_oversized_file_rejected(self, storage: LocalMediaStorage, settings: Settings) -> None:
        large_data = b"\xff\xd8\xff" + b"\x00" * (2 * 1024 * 1024)  # 2 MB JPEG header + data
        transport = _make_transport([_make_response(200, large_data, "image/jpeg")])
        downloader = MediaDownloader(transport, storage, settings)
        metrics = DownloadMetrics()

        result = await downloader.download_image(
            "https://example.com/huge.jpg",
            ad_id=9,
            media_asset_id=9,
            metrics=metrics,
        )

        assert result.success is False
        assert "too large" in (result.error or "").lower()

    @pytest.mark.asyncio
    async def test_empty_url_returns_failure(self, storage: LocalMediaStorage, settings: Settings) -> None:
        transport = _make_transport([])
        downloader = MediaDownloader(transport, storage, settings)

        result = await downloader.download_image(
            "",
            ad_id=10,
            media_asset_id=10,
        )

        assert result.success is False
        assert "empty URL" in (result.error or "")

    @pytest.mark.asyncio
    async def test_magic_bytes_detection(self) -> None:
        assert MediaDownloader._detect_mime(b"\xff\xd8\xff\xe0") == "image/jpeg"
        assert MediaDownloader._detect_mime(b"\x89PNG\r\n\x1a\n") == "image/png"
        assert MediaDownloader._detect_mime(b"GIF89a") == "image/gif"
        assert MediaDownloader._detect_mime(b"RIFF\x00\x00\x00\x00WEBP") == "image/webp"
        assert MediaDownloader._detect_mime(b"random data") is None

    @pytest.mark.asyncio
    async def test_metrics_accumulation(self, storage: LocalMediaStorage, settings: Settings) -> None:
        png_data = _make_png()
        transport = _make_transport([
            _make_response(200, png_data, "image/png"),
            _make_response(404),
            _make_response(403),
        ])
        downloader = MediaDownloader(transport, storage, settings)
        metrics = DownloadMetrics()

        for url, ad_id in [
            ("https://a.com/1.png", 1),
            ("https://a.com/2.png", 2),
            ("https://a.com/3.png", 3),
        ]:
            await downloader.download_image(url, ad_id=ad_id, media_asset_id=ad_id, metrics=metrics)

        assert metrics.successful == 1
        assert metrics.failed == 2
        assert metrics.not_found == 1
        assert metrics.forbidden == 1

    @pytest.mark.asyncio
    async def test_sha256_content_dedup(self, storage: LocalMediaStorage, settings: Settings) -> None:
        """Same content from different URLs gets the same SHA-256."""
        png_data = _make_png()
        sha = hashlib.sha256(png_data).hexdigest()

        for i, url in enumerate(["https://a.com/1.png", "https://b.com/2.png"]):
            transport = _make_transport([_make_response(200, png_data, "image/png")])
            downloader = MediaDownloader(transport, storage, settings)
            result = await downloader.download_image(url, ad_id=i + 1, media_asset_id=i + 1)
            assert result.sha256 == sha
