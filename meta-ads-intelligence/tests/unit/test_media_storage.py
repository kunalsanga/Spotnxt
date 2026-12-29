"""Unit tests for LocalMediaStorage."""
from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path

import pytest

from app.services.media_storage import LocalMediaStorage


@pytest.fixture
def storage(tmp_path: Path) -> LocalMediaStorage:
    return LocalMediaStorage(base_dir=str(tmp_path / "media"))


class TestLocalMediaStorage:
    """Core storage operations."""

    def test_save_and_get_bytes(self, storage: LocalMediaStorage) -> None:
        data = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100  # fake PNG
        key = hashlib.sha256(data).hexdigest() + ".png"
        result = storage.get_path(key)
        assert not Path(result).exists()

        import asyncio
        asyncio.run(storage.save(key, data, "image/png"))

        assert storage.exists(key)
        assert storage.get_bytes(key) == data

    def test_save_atomic_write(self, storage: LocalMediaStorage) -> None:
        """Verify no .tmp files remain after a successful save."""
        data = b"\xff\xd8\xff\xe0" + b"\x00" * 50  # fake JPEG
        key = hashlib.sha256(data).hexdigest() + ".jpg"

        import asyncio
        asyncio.run(storage.save(key, data, "image/jpeg"))

        parent = Path(storage.get_path(key)).parent
        tmp_files = list(parent.glob("*.tmp"))
        assert len(tmp_files) == 0

    def test_delete_existing(self, storage: LocalMediaStorage) -> None:
        data = b"GIF89a" + b"\x00" * 10
        key = hashlib.sha256(data).hexdigest() + ".gif"

        import asyncio
        asyncio.run(storage.save(key, data, "image/gif"))
        assert storage.exists(key)

        result = asyncio.run(storage.delete(key))
        assert result is True
        assert not storage.exists(key)

    def test_delete_nonexistent(self, storage: LocalMediaStorage) -> None:
        import asyncio
        result = asyncio.run(storage.delete("nonexistent.bin"))
        assert result is False

    def test_save_idempotent(self, storage: LocalMediaStorage) -> None:
        """Saving the same key twice overwrites cleanly."""
        data = b"\x89PNG\r\n\x1a\n" + b"\xff" * 80
        key = hashlib.sha256(data).hexdigest() + ".png"

        import asyncio
        asyncio.run(storage.save(key, data, "image/png"))
        asyncio.run(storage.save(key, data, "image/png"))

        assert storage.get_bytes(key) == data

    def test_key_from_sha256(self, storage: LocalMediaStorage) -> None:
        """Keys use SHA-256 as filename for natural dedup."""
        data = b"test content"
        sha = hashlib.sha256(data).hexdigest()
        expected = sha + ".bin"

        import asyncio
        asyncio.run(storage.save(expected, data))

        assert storage.exists(expected)
        assert storage.get_path(expected).endswith(expected)

    def test_guess_ext_magic_bytes(self, storage: LocalMediaStorage) -> None:
        assert storage._guess_ext(None, b"\xff\xd8\xff", None) == ".jpg"
        assert storage._guess_ext(None, b"\x89PNG\r\n\x1a\n", None) == ".png"
        assert storage._guess_ext(None, b"GIF89a", None) == ".gif"
        assert storage._guess_ext(None, b"RIFF\x00\x00\x00\x00WEBP", None) == ".webp"

    def test_guess_ext_from_mime(self, storage: LocalMediaStorage) -> None:
        assert storage._guess_ext("image/jpeg", b"", None) == ".jpg"
        assert storage._guess_ext("image/png", b"", None) == ".png"
        assert storage._guess_ext("image/webp", b"", None) == ".webp"
        assert storage._guess_ext("image/gif", b"", None) == ".gif"

    def test_guess_ext_from_url(self, storage: LocalMediaStorage) -> None:
        ext = storage._guess_ext(None, b"\x00\x00", "https://example.com/photo.jpg")
        assert ext == ".jpg"

    def test_get_bytes_missing(self, storage: LocalMediaStorage) -> None:
        assert storage.get_bytes("nonexistent.bin") is None
