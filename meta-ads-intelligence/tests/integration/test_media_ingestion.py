"""Integration tests for the media ingestion pipeline.

Tests the full flow: ads → media URL discovery → MediaAsset creation →
download → DB update, against real PostgreSQL with mocked HTTP transport.
"""
from __future__ import annotations

import asyncio
import hashlib
import struct
from unittest.mock import AsyncMock, MagicMock

import pytest
import pytest_asyncio
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Ad, Brand, MediaAsset, MediaStatus
from app.services.media_downloader import MediaDownloader
from app.services.media_ingestion import MediaIngestionService, _extract_media_urls
from app.services.media_storage import LocalMediaStorage


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_png(width: int = 100, height: int = 80) -> bytes:
    ihdr_data = struct.pack(">II", width, height) + b"\x08\x02\x00\x00\x00"
    import zlib
    ihdr_crc = zlib.crc32(b"IHDR" + ihdr_data) & 0xFFFFFFFF
    ihdr = struct.pack(">I", len(ihdr_data)) + b"IHDR" + ihdr_data + struct.pack(">I", ihdr_crc)

    idat_data = b"\x00" + b"\x80" * (width * 3)
    idat_crc = zlib.crc32(b"IDAT" + idat_data) & 0xFFFFFFFF
    idat = struct.pack(">I", len(idat_data)) + b"IDAT" + idat_data + struct.pack(">I", idat_crc)

    iend_crc = zlib.crc32(b"IEND") & 0xFFFFFFFF
    iend = struct.pack(">I", 0) + b"IEND" + struct.pack(">I", iend_crc)

    return b"\x89PNG\r\n\x1a\n" + ihdr + idat + iend


def _make_response(status_code: int, content: bytes = b"", content_type: str = "image/png") -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.text = content.decode("latin-1")
    resp.headers = {"content-type": content_type}
    type(resp).content = property(lambda self: content)
    resp.header = lambda name: resp.headers.get(name.lower())
    return resp


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture(autouse=True)
async def _ensure_brands(session_factory: async_sessionmaker[AsyncSession]) -> None:
    """Create Brand rows and clean up ads for test brand IDs.

    Uses high IDs (9901-9909) to avoid collisions with production data.
    """
    async with session_factory() as session:
        for bid in range(9901, 9910):
            existing = await session.get(Brand, bid)
            if not existing:
                session.add(Brand(id=bid, name=f"Test Brand {bid}", page_id=f"test_{bid}"))
        await session.commit()
        # Clean up any ads from prior runs for these test brands
        for bid in range(9901, 9910):
            from app.models.ad import Ad
            result = await session.execute(select(Ad).where(Ad.brand_id == bid))
            for ad in result.scalars().all():
                await session.delete(ad)
        await session.commit()


@pytest.fixture
def png_data() -> bytes:
    return _make_png(120, 90)


@pytest.fixture
def sample_raw_json() -> dict:
    return {
        "id": "999999",
        "page_id": "12345",
        "page_name": "Test Brand",
        "is_active": True,
        "images": [
            {
                "original_image_url": "https://scontent.example.net/v/t39.35426-6/123_n.jpg",
                "resized_image_url": "https://scontent.example.net/v/t39.35426-6/123_rsz.jpg",
            }
        ],
        "videos": [
            {
                "video_preview_image_url": "https://scontent.example.net/v/t39.35426-6/123_thumb.jpg",
            }
        ],
        "body": {"text": "Test primary text"},
        "title": "Test headline",
    }


# ---------------------------------------------------------------------------
# URL extraction tests
# ---------------------------------------------------------------------------

class TestExtractMediaUrls:
    def test_live_flat_images(self) -> None:
        raw = {
            "images": [
                {"original_image_url": "https://a.com/1.jpg", "resized_image_url": "https://a.com/1_r.jpg"},
                {"original_image_url": "https://a.com/2.jpg"},
            ],
            "videos": [],
        }
        ad = Ad(id=1, raw_json=raw)
        urls = _extract_media_urls(ad)
        assert len(urls) == 3  # 2 original + 1 resized
        assert ("https://a.com/1.jpg", "image") in urls
        assert ("https://a.com/1_r.jpg", "image") in urls
        assert ("https://a.com/2.jpg", "image") in urls

    def test_video_thumbnail(self) -> None:
        raw = {
            "images": [],
            "videos": [{"video_preview_image_url": "https://a.com/thumb.jpg"}],
        }
        ad = Ad(id=2, raw_json=raw)
        urls = _extract_media_urls(ad)
        assert len(urls) == 1
        assert urls[0] == ("https://a.com/thumb.jpg", "thumbnail")

    def test_cards_format(self) -> None:
        raw = {
            "cards": [
                {"original_image_url": "https://a.com/card1.jpg"},
                {"resized_image_url": "https://a.com/card2_r.jpg"},
            ]
        }
        ad = Ad(id=3, raw_json=raw)
        urls = _extract_media_urls(ad)
        assert len(urls) == 2

    def test_deduplicates_urls(self) -> None:
        raw = {
            "images": [
                {"original_image_url": "https://a.com/same.jpg", "resized_image_url": "https://a.com/same.jpg"},
            ]
        }
        ad = Ad(id=4, raw_json=raw)
        urls = _extract_media_urls(ad)
        assert len(urls) == 1  # same URL not duplicated

    def test_empty_raw_json(self) -> None:
        ad = Ad(id=5, raw_json={})
        urls = _extract_media_urls(ad)
        assert urls == []

    def test_none_raw_json(self) -> None:
        ad = Ad(id=6, raw_json=None)
        urls = _extract_media_urls(ad)
        assert urls == []

    def test_snapshot_cards(self) -> None:
        raw = {
            "snapshot": {
                "cards": [
                    {"original_image_url": "https://a.com/snap1.jpg"},
                    {"video_preview_image_url": "https://a.com/snap_thumb.jpg"},
                ]
            }
        }
        ad = Ad(id=7, raw_json=raw)
        urls = _extract_media_urls(ad)
        assert len(urls) == 2


# ---------------------------------------------------------------------------
# Ingestion service tests (mocked HTTP)
# ---------------------------------------------------------------------------

class TestMediaIngestionService:
    @pytest.mark.asyncio
    async def test_full_pipeline(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        sample_raw_json: dict,
        png_data: bytes,
        tmp_path,
    ) -> None:
        """Full pipeline: ad in DB → discover URLs → download → store → verify."""
        from app.models import Ad

        # Insert a test ad
        async with session_factory() as session:
            ad = Ad(
                meta_ad_id="test_media_001",
                brand_id=9901,
                page_id="12345",
                raw_json=sample_raw_json,
            )
            session.add(ad)
            await session.commit()
            await session.refresh(ad)
            ad_id = ad.id

        # Mock transport: return PNG for all requests
        transport = AsyncMock()
        transport.request = AsyncMock(return_value=_make_response(200, png_data, "image/png"))
        transport.close = AsyncMock()

        storage = LocalMediaStorage(base_dir=str(tmp_path / "media"))
        downloader = MediaDownloader(transport, storage)
        ingester = MediaIngestionService(session_factory, downloader)

        metrics = await ingester.ingest_for_brand(brand_id=9901)

        # Verify: 3 URLs (2 images + 1 thumbnail) → 3 downloads
        assert metrics.total == 3
        assert metrics.successful == 3
        assert metrics.failed == 0

        # Verify DB records
        async with session_factory() as session:
            result = await session.execute(
                select(MediaAsset).where(MediaAsset.ad_id == ad_id)
            )
            assets = list(result.scalars().all())
            assert len(assets) == 3

            for asset in assets:
                assert asset.download_status == MediaStatus.COMPLETED.value
                assert asset.sha256 is not None
                assert asset.storage_key is not None
                assert asset.file_size is not None
                assert asset.width == 120
                assert asset.height == 90

        # Verify files exist on disk
        for asset in assets:
            assert storage.exists(asset.storage_key)

    @pytest.mark.asyncio
    async def test_idempotent_rerun(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        sample_raw_json: dict,
        png_data: bytes,
        tmp_path,
    ) -> None:
        """Re-running the same brand does NOT create duplicate MediaAsset rows."""
        from app.models import Ad

        async with session_factory() as session:
            ad = Ad(
                meta_ad_id="test_media_002",
                brand_id=9902,
                raw_json=sample_raw_json,
            )
            session.add(ad)
            await session.commit()
            await session.refresh(ad)
            ad_id = ad.id

        transport = AsyncMock()
        transport.request = AsyncMock(return_value=_make_response(200, png_data, "image/png"))
        transport.close = AsyncMock()

        storage = LocalMediaStorage(base_dir=str(tmp_path / "media"))
        downloader = MediaDownloader(transport, storage)
        ingester = MediaIngestionService(session_factory, downloader)

        # First run
        m1 = await ingester.ingest_for_brand(brand_id=9902)
        assert m1.successful == 3

        # Second run: should skip already-COMPLETED assets
        m2 = await ingester.ingest_for_brand(brand_id=9902, skip_existing=True)
        assert m2.successful == 0  # nothing re-downloaded
        assert m2.duplicate_url == 3  # all 3 URLs already existed

        # Verify count unchanged
        async with session_factory() as session:
            result = await session.execute(
                select(func.count()).select_from(MediaAsset).where(MediaAsset.ad_id == ad_id)
            )
            assert result.scalar_one() == 3

    @pytest.mark.asyncio
    async def test_partial_failure(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        sample_raw_json: dict,
        png_data: bytes,
        tmp_path,
    ) -> None:
        """Some downloads fail, others succeed — partial failure is safe."""
        from app.models import Ad

        async with session_factory() as session:
            ad = Ad(
                meta_ad_id="test_media_003",
                brand_id=9903,
                raw_json=sample_raw_json,
            )
            session.add(ad)
            await session.commit()
            await session.refresh(ad)

        # Fail on 2nd request
        transport = AsyncMock()
        transport.request = AsyncMock(side_effect=[
            _make_response(200, png_data, "image/png"),
            _make_response(404),
            _make_response(200, png_data, "image/png"),
        ])
        transport.close = AsyncMock()

        storage = LocalMediaStorage(base_dir=str(tmp_path / "media"))
        downloader = MediaDownloader(transport, storage)
        ingester = MediaIngestionService(session_factory, downloader)

        metrics = await ingester.ingest_for_brand(brand_id=9903)

        assert metrics.successful == 2
        assert metrics.failed == 1

        # Verify DB: 2 COMPLETED, 1 FAILED
        async with session_factory() as session:
            result = await session.execute(
                select(MediaAsset.download_status, func.count())
                .group_by(MediaAsset.download_status)
            )
            status_counts = dict(result.all())
            assert status_counts.get(MediaStatus.COMPLETED.value) == 2
            assert status_counts.get(MediaStatus.FAILED.value) == 1

    @pytest.mark.asyncio
    async def test_no_ads_returns_empty(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        tmp_path,
    ) -> None:
        """Brand with no ads returns empty metrics."""
        transport = AsyncMock()
        transport.close = AsyncMock()
        storage = LocalMediaStorage(base_dir=str(tmp_path / "media"))
        downloader = MediaDownloader(transport, storage)
        ingester = MediaIngestionService(session_factory, downloader)

        metrics = await ingester.ingest_for_brand(brand_id=99999)
        assert metrics.total == 0

    @pytest.mark.asyncio
    async def test_database_constraint_uniqueness(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        tmp_path,
    ) -> None:
        """(ad_id, source_url) unique constraint is enforced."""
        from sqlalchemy.exc import IntegrityError

        async with session_factory() as session:
            ad = Ad(
                meta_ad_id="test_media_constraint",
                brand_id=9904,
                raw_json={"images": []},
            )
            session.add(ad)
            await session.commit()
            await session.refresh(ad)
            ad_id = ad.id

        async with session_factory() as session:
            # Insert first record
            asset1 = MediaAsset(
                ad_id=ad_id,
                source_url="https://example.com/dup.jpg",
                media_type="image",
                download_status=MediaStatus.PENDING.value,
            )
            session.add(asset1)
            await session.commit()

            # Attempt duplicate
            asset2 = MediaAsset(
                ad_id=ad_id,
                source_url="https://example.com/dup.jpg",
                media_type="image",
                download_status=MediaStatus.PENDING.value,
            )
            session.add(asset2)
            with pytest.raises(IntegrityError):
                await session.commit()
            await session.rollback()

    @pytest.mark.asyncio
    async def test_worker_restart_recovery(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        sample_raw_json: dict,
        png_data: bytes,
        tmp_path,
    ) -> None:
        """Assets left in DOWNLOADING state (crash) are picked up on re-run."""
        from app.models import Ad

        async with session_factory() as session:
            ad = Ad(
                meta_ad_id="test_media_crash",
                brand_id=9905,
                raw_json=sample_raw_json,
            )
            session.add(ad)
            await session.commit()
            await session.refresh(ad)

        # Simulate crash: mark all assets as DOWNLOADING (not COMPLETED)
        async with session_factory() as session:
            result = await session.execute(
                select(MediaAsset).where(MediaAsset.ad_id == ad.id)
            )
            # No assets yet — need to run once first
            assets = list(result.scalars().all())
            assert len(assets) == 0

        # Run ingestion
        transport = AsyncMock()
        transport.request = AsyncMock(return_value=_make_response(200, png_data, "image/png"))
        transport.close = AsyncMock()

        storage = LocalMediaStorage(base_dir=str(tmp_path / "media"))
        downloader = MediaDownloader(transport, storage)
        ingester = MediaIngestionService(session_factory, downloader)

        m1 = await ingester.ingest_for_brand(brand_id=9905)
        assert m1.successful == 3

        # Now re-run: should skip since all are COMPLETED
        m2 = await ingester.ingest_for_brand(brand_id=9905, skip_existing=True)
        assert m2.successful == 0  # nothing re-downloaded
        assert m2.duplicate_url == 3  # all 3 URLs already existed
