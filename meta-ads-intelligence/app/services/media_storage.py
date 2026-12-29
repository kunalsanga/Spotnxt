"""Object storage abstraction for media assets.

The service layer depends only on :class:`MediaStorage`.  Concrete
implementations: :class:`LocalMediaStorage` (Phase 3A), S3, R2, etc.
This lets us swap backends without touching the downloader or DB layer.
"""
from __future__ import annotations

import abc
import hashlib
import logging
import os
import shutil
from pathlib import Path

logger = logging.getLogger(__name__)


class MediaStorage(abc.ABC):
    """Interface every storage backend must implement."""

    @abc.abstractmethod
    async def save(self, key: str, data: bytes, content_type: str | None = None) -> str:
        """Persist *data* under *key*.  Returns the storage path/URI.

        Implementations MUST be idempotent: saving the same key twice
        overwrites the previous file and returns the same storage key.
        """

    @abc.abstractmethod
    def exists(self, key: str) -> bool:
        """Return True if the key already exists in storage."""

    @abc.abstractmethod
    async def delete(self, key: str) -> bool:
        """Delete the object.  Returns True if it existed."""

    @abc.abstractmethod
    def get_path(self, key: str) -> str:
        """Return the local filesystem path or URI for *key*."""

    @abc.abstractmethod
    def get_bytes(self, key: str) -> bytes | None:
        """Return the raw bytes for *key*, or None if missing."""


class LocalMediaStorage(MediaStorage):
    """Filesystem-backed media storage.

    Layout::

        base_dir/
          images/
            <sha256>.<ext>

    Using the SHA-256 hash as the filename guarantees:
    - no collisions for different content
    - natural dedup (same content → same file)
    - deterministic keys (idempotent saves)
    """

    def __init__(self, base_dir: str = "media") -> None:
        self.base_dir = Path(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.images_dir = self.base_dir / "images"
        self.images_dir.mkdir(parents=True, exist_ok=True)

    def _key_path(self, key: str) -> Path:
        # key is expected to be "<sha256>.<ext>"
        return self.images_dir / key

    def _derive_key(self, content: bytes, content_type: str | None, url: str | None) -> str:
        """Derive a deterministic storage key from content + metadata."""
        sha = hashlib.sha256(content).hexdigest()
        ext = self._guess_ext(content_type, content, url)
        return f"{sha}{ext}"

    def _guess_ext(self, content_type: str | None, data: bytes, url: str | None) -> str:
        """Best-effort extension from MIME / magic bytes / URL."""
        mime_map = {
            "image/jpeg": ".jpg",
            "image/png": ".png",
            "image/gif": ".gif",
            "image/webp": ".webp",
            "image/svg+xml": ".svg",
            "image/avif": ".avif",
        }
        if content_type:
            ct = content_type.split(";")[0].strip().lower()
            if ct in mime_map:
                return mime_map[ct]
        # Magic bytes
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            return ".png"
        if data[:3] == b"\xff\xd8\xff":
            return ".jpg"
        if data[:4] == b"GIF8":
            return ".gif"
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return ".webp"
        # URL fallback
        if url:
            from urllib.parse import urlparse
            path = urlparse(url).path
            if "." in path.split("/")[-1]:
                ext = "." + path.split("/")[-1].rsplit(".", 1)[-1][:8]
                return ext
        return ".bin"

    async def save(self, key: str, data: bytes, content_type: str | None = None) -> str:
        path = self._key_path(key)
        # Atomic write: write to temp, then rename
        tmp = path.with_suffix(path.suffix + ".tmp")
        try:
            tmp.write_bytes(data)
            shutil.move(str(tmp), str(path))
        except Exception:
            if tmp.exists():
                tmp.unlink()
            raise
        logger.debug("Stored %d bytes -> %s", len(data), key)
        return key

    def exists(self, key: str) -> bool:
        return self._key_path(key).exists()

    async def delete(self, key: str) -> bool:
        path = self._key_path(key)
        if path.exists():
            path.unlink()
            return True
        return False

    def get_path(self, key: str) -> str:
        return str(self._key_path(key))

    def get_bytes(self, key: str) -> bytes | None:
        path = self._key_path(key)
        if path.exists():
            return path.read_bytes()
        return None
