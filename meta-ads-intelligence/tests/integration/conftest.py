"""Integration test bootstrap.

Ensures the test PostgreSQL database exists (creating it if needed),
runs Alembic migrations against it, and exposes async session fixtures.
If PostgreSQL is unreachable the integration suite is skipped with a
clear message (unit tests never need a database).
"""
from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

DEFAULT_TEST_URL = "postgresql+asyncpg://postgres:postgres@localhost:5432/meta_ads_intelligence_test"

TABLE_NAMES = ["creative_media", "ads", "scrape_jobs", "brands", "campaigns"]


async def _ensure_database(url: str) -> None:
    parsed = make_url(url)
    db_name = parsed.database
    assert db_name, "test database URL must include a database name"
    assert re.fullmatch(r"[a-zA-Z0-9_]+", db_name), f"unsafe db name {db_name!r}"

    import asyncpg

    conn = await asyncpg.connect(
        host=parsed.host,
        port=parsed.port or 5432,
        user=parsed.username,
        password=parsed.password,
        database="postgres",
    )
    try:
        exists = await conn.fetchval(
            "SELECT 1 FROM pg_database WHERE datname = $1", db_name
        )
        if not exists:
            await conn.execute(f'CREATE DATABASE "{db_name}"')
    finally:
        await conn.close()


def _run_migrations(url: str) -> None:
    """Sync wrapper: Alembic's env.py calls asyncio.run() itself, so this
    must run OUTSIDE any running event loop (never from an async context)."""
    from alembic import command
    from alembic.config import Config

    os.environ["TEST_DATABASE_URL"] = url
    root = Path(__file__).resolve().parents[2]
    cfg = Config(str(root / "alembic.ini"))
    command.upgrade(cfg, "head")


@pytest.fixture(scope="session")
def test_db_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL", DEFAULT_TEST_URL)
    try:
        asyncio.run(_ensure_database(url))
        _run_migrations(url)
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"PostgreSQL not available for integration tests: {exc}")
    return url


@pytest.fixture
def engine(test_db_url: str) -> AsyncEngine:
    """Function-scoped so the pool is created inside each test's event
    loop (pytest-asyncio creates a fresh loop per test on Windows).
    NullPool avoids connections lingering across loops."""
    eng = create_async_engine(test_db_url, poolclass=NullPool)
    yield eng
    asyncio.run(eng.dispose())


@pytest.fixture
def session_factory(engine: AsyncEngine):
    return async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


@pytest.fixture
async def session(session_factory):
    async with session_factory() as s:
        yield s


@pytest.fixture(autouse=True)
async def _clean_tables(engine: AsyncEngine):
    """Truncate all tables before each test so tests are independent."""
    async with engine.begin() as conn:
        await conn.execute(
            text(f"TRUNCATE {', '.join(TABLE_NAMES)} RESTART IDENTITY CASCADE")
        )
    yield