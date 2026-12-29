"""Media ingestion service — the ad→media→DB pipeline.

After ads are scraped and persisted, this service:

1. Extracts media URLs from each ad's raw_json (or NormalizedAd).
2. Creates MediaAsset rows with status=PENDING (idempotent via
   (ad_id, source_url) unique constraint).
3. Downloads images via :class:`MediaDownloader`.
4. Updates MediaAsset rows with SHA-256, storage_key, dimensions, etc.
5. Returns download metrics for reporting.

Design:
- Idempotent: re-running the same ads never duplicates MediaAsset rows.
- Resumable: already-COMPLETED downloads are skipped.
- Partial failure: one failed image does not fail the entire batch.
- Bounded concurrency: controlled by the downloader's semaphore.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.models import Ad, MediaAsset, MediaStatus
from app.services.media_downloader import DownloadMetrics, MediaDownloader
from app.services.media_storage import LocalMediaStorage, MediaStorage

logger = logging.getLogger(__name__)


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _extract_media_urls(ad: Ad) -> list[tuple[str, str]]:
    """Extract (url, media_type) pairs from an ad's raw_json.

    Returns a list of (source_url, media_type) tuples.  media_type is
    one of: "image", "thumbnail".

    This extracts from the live-flat format, cards format, and legacy
    ad_creative_* arrays — matching the normalization layer's coverage.
    """
    urls: list[tuple[str, str]] = []
    seen: set[str] = set()
    raw = ad.raw_json or {}

    def _add(url: str | None, media_type: str) -> None:
        if url and url not in seen:
            seen.add(url)
            urls.append((url, media_type))

    # Live flat: images[], videos[].video_preview_image_url
    images = raw.get("images") or []
    if isinstance(images, list):
        for img in images:
            if isinstance(img, dict):
                _add(img.get("original_image_url"), "image")
                _add(img.get("resized_image_url"), "image")

    videos = raw.get("videos") or []
    if isinstance(videos, list):
        for vid in videos:
            if isinstance(vid, dict):
                _add(vid.get("video_preview_image_url"), "thumbnail")

    # Cards format
    cards = raw.get("cards") or []
    if isinstance(cards, list):
        for card in cards:
            if isinstance(card, dict):
                _add(card.get("original_image_url"), "image")
                _add(card.get("resized_image_url"), "image")
                _add(card.get("video_preview_image_url"), "thumbnail")

    # Legacy ad_creative_* arrays (via snapshot.cards)
    snapshot = raw.get("snapshot") or {}
    snap_cards = snapshot.get("cards") if isinstance(snapshot, dict) else None
    if isinstance(snap_cards, list):
        for card in snap_cards:
            if isinstance(card, dict):
                _add(card.get("original_image_url"), "image")
                _add(card.get("resized_image_url"), "image")
                _add(card.get("video_preview_image_url"), "thumbnail")

    return urls


class MediaIngestionService:
    """Orchestrates media discovery + download + persistence."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        downloader: MediaDownloader,
        settings: Settings | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._downloader = downloader
        self._settings = settings or get_settings()

    async def ingest_for_brand(
        self,
        brand_id: int,
        *,
        max_media: int | None = None,
        skip_existing: bool = True,
    ) -> DownloadMetrics:
        """Download media for all ads belonging to a brand.

        Returns aggregate download metrics.
        """
        metrics = DownloadMetrics()

        async with self._session_factory() as session:
            result = await session.execute(
                select(Ad.id, Ad.raw_json).where(Ad.brand_id == brand_id)
            )
            ad_rows = result.all()

        if not ad_rows:
            return metrics

        # Step 1: discover all media URLs and create PENDING records
        media_plan: list[tuple[int, str, str]] = []  # (ad_id, url, type)
        async with self._session_factory() as session:
            for ad_id, raw_json in ad_rows:
                ad = Ad(id=ad_id, raw_json=raw_json)
                for url, mtype in _extract_media_urls(ad):
                    media_plan.append((ad_id, url, mtype))

            # Idempotent insert of PENDING records
            if media_plan:
                inserted = await self._upsert_media_records(session, media_plan)
                await session.commit()
                metrics.duplicate_url = len(media_plan) - inserted
                metrics.total = len(media_plan)
                logger.debug(
                    "Brand %d: discovered %d media URLs (%d new, %d existing)",
                    brand_id, len(media_plan), inserted, metrics.duplicate_url,
                )

        if not media_plan:
            return metrics

        # Step 2: download PENDING/FAILED assets
        async with self._session_factory() as session:
            if skip_existing:
                stmt = (
                    select(MediaAsset)
                    .where(
                        MediaAsset.ad_id.in_(ad_id for ad_id, _, _ in media_plan),
                        MediaAsset.download_status.in_([
                            MediaStatus.PENDING.value,
                            MediaStatus.FAILED.value,
                        ]),
                    )
                    .order_by(MediaAsset.id)
                )
            else:
                stmt = (
                    select(MediaAsset)
                    .where(
                        MediaAsset.ad_id.in_(ad_id for ad_id, _, _ in media_plan),
                    )
                    .order_by(MediaAsset.id)
                )
            if max_media:
                stmt = stmt.limit(max_media)
            result = await session.execute(stmt)
            assets = list(result.scalars().all())

        if not assets:
            return metrics

        # Mark all as DOWNLOADING
        async with self._session_factory() as session:
            asset_ids = [a.id for a in assets]
            await session.execute(
                update(MediaAsset)
                .where(MediaAsset.id.in_(asset_ids))
                .values(
                    download_status=MediaStatus.DOWNLOADING.value,
                    attempt_count=MediaAsset.attempt_count + 1,
                )
            )
            await session.commit()

        # Step 3: download each asset
        for asset in assets:
            try:
                dl_result = await self._downloader.download_image(
                    asset.source_url,
                    ad_id=asset.ad_id,
                    media_asset_id=asset.id,
                    media_type=asset.media_type,
                    metrics=metrics,
                )
            except Exception as exc:
                dl_result = None
                logger.warning("Media download exception for asset %d: %s", asset.id, exc)

            # Update DB record
            async with self._session_factory() as session:
                db_asset = await session.get(MediaAsset, asset.id)
                if db_asset is None:
                    continue

                if dl_result and dl_result.success:
                    db_asset.download_status = MediaStatus.COMPLETED.value
                    db_asset.storage_key = dl_result.storage_key
                    db_asset.sha256 = dl_result.sha256
                    db_asset.mime_type = dl_result.mime_type
                    db_asset.file_size = dl_result.file_size
                    db_asset.width = dl_result.width
                    db_asset.height = dl_result.height
                    db_asset.http_status = dl_result.http_status
                    db_asset.error_message = None
                else:
                    db_asset.download_status = MediaStatus.FAILED.value
                    db_asset.http_status = dl_result.http_status if dl_result else None
                    db_asset.error_message = (dl_result.error if dl_result else "unknown error")[:2000]

                await session.commit()

        return metrics

    async def ingest_batch(
        self,
        ad_ids: list[int],
        *,
        max_media: int | None = None,
    ) -> DownloadMetrics:
        """Download media for an explicit list of ad IDs."""
        metrics = DownloadMetrics()

        async with self._session_factory() as session:
            result = await session.execute(
                select(Ad.id, Ad.raw_json).where(Ad.id.in_(ad_ids))
            )
            ad_rows = result.all()

        if not ad_rows:
            return metrics

        media_plan: list[tuple[int, str, str]] = []
        async with self._session_factory() as session:
            for ad_id, raw_json in ad_rows:
                ad = Ad(id=ad_id, raw_json=raw_json)
                for url, mtype in _extract_media_urls(ad):
                    media_plan.append((ad_id, url, mtype))

            if media_plan:
                inserted = await self._upsert_media_records(session, media_plan)
                await session.commit()
                metrics.duplicate_url = len(media_plan) - inserted
                metrics.total = len(media_plan)

        if not media_plan:
            return metrics

        async with self._session_factory() as session:
            stmt = (
                select(MediaAsset)
                .where(
                    MediaAsset.ad_id.in_(ad_ids),
                    MediaAsset.download_status.in_([
                        MediaStatus.PENDING.value,
                        MediaStatus.FAILED.value,
                    ]),
                )
                .order_by(MediaAsset.id)
            )
            if max_media:
                stmt = stmt.limit(max_media)
            result = await session.execute(stmt)
            assets = list(result.scalars().all())

        if not assets:
            return metrics

        # Mark as DOWNLOADING
        async with self._session_factory() as session:
            asset_ids = [a.id for a in assets]
            await session.execute(
                update(MediaAsset)
                .where(MediaAsset.id.in_(asset_ids))
                .values(
                    download_status=MediaStatus.DOWNLOADING.value,
                    attempt_count=MediaAsset.attempt_count + 1,
                )
            )
            await session.commit()

        for asset in assets:
            try:
                dl_result = await self._downloader.download_image(
                    asset.source_url,
                    ad_id=asset.ad_id,
                    media_asset_id=asset.id,
                    media_type=asset.media_type,
                    metrics=metrics,
                )
            except Exception as exc:
                dl_result = None
                logger.warning("Media download exception for asset %d: %s", asset.id, exc)

            async with self._session_factory() as session:
                db_asset = await session.get(MediaAsset, asset.id)
                if db_asset is None:
                    continue
                if dl_result and dl_result.success:
                    db_asset.download_status = MediaStatus.COMPLETED.value
                    db_asset.storage_key = dl_result.storage_key
                    db_asset.sha256 = dl_result.sha256
                    db_asset.mime_type = dl_result.mime_type
                    db_asset.file_size = dl_result.file_size
                    db_asset.width = dl_result.width
                    db_asset.height = dl_result.height
                    db_asset.http_status = dl_result.http_status
                    db_asset.error_message = None
                else:
                    db_asset.download_status = MediaStatus.FAILED.value
                    db_asset.http_status = dl_result.http_status if dl_result else None
                    db_asset.error_message = (dl_result.error if dl_result else "unknown")[:2000]
                await session.commit()

        return metrics

    async def _upsert_media_records(
        self,
        session: AsyncSession,
        plan: list[tuple[int, str, str]],
    ) -> int:
        """Insert PENDING media records; return count of newly inserted."""
        if not plan:
            return 0
        values = [
            {"ad_id": ad_id, "source_url": url, "media_type": mtype}
            for ad_id, url, mtype in plan
        ]
        stmt = pg_insert(MediaAsset).values(values)
        stmt = stmt.on_conflict_do_nothing(
            index_elements=["ad_id", "source_url"],
        ).returning(MediaAsset.id)
        conn = await session.connection()
        result = await conn.execute(stmt)
        rows = result.fetchall()
        return len(rows)


def build_media_pipeline(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings | None = None,
    *,
    transport=None,
    fixture_mode: bool = False,
) -> MediaIngestionService:
    """Build a fully-wired media ingestion service.

    Media runs through its OWN ``MediaDownloader`` with an independent rate
    limiter, concurrency semaphore, retries and timeouts - completely
    isolated from the Meta API request budget (TASK 9).

    Parameters
    ----------
    session_factory : the app's async session factory.
    settings : optional Settings override.
    transport : optional real HTTP transport (e.g. ``source._transport``).
        When None and ``fixture_mode`` is True, a mock transport serving a
        tiny fake PNG is used so fixture brands exercise the full media
        pipeline without network access.
    """
    settings = settings or get_settings()
    storage = LocalMediaStorage(base_dir=settings.media_storage_dir)

    if transport is None and fixture_mode:
        # Fixture media URLs are placeholders - serve a minimal fake PNG.
        from unittest.mock import AsyncMock, MagicMock

        fake_png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
        resp = MagicMock()
        resp.status_code = 200
        resp.text = fake_png.decode("latin-1")
        resp.headers = {"content-type": "image/png"}
        type(resp).content = property(lambda self: fake_png)
        resp.header = lambda name: {"content-type": "image/png"}.get(name.lower())
        mock_transport = AsyncMock()
        mock_transport.request = AsyncMock(return_value=resp)
        mock_transport.close = AsyncMock()
        transport = mock_transport

    downloader = MediaDownloader(transport, storage, settings)
    return MediaIngestionService(session_factory, downloader, settings)
