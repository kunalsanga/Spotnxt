"""retry_async unit tests."""
from __future__ import annotations

import httpx
import pytest

from app.core.retry import RequestMetrics, RetryExhaustedError, retry_async
from app.sources.base import HttpResponse


class _FakeResponse:
    def __init__(self, status_code: int, headers: dict | None = None) -> None:
        self.status_code = status_code
        self.headers = headers or {}


async def test_success_first_try() -> None:
    calls = 0

    async def fn():
        nonlocal calls
        calls += 1
        return _FakeResponse(200)

    result = await retry_async(fn, max_retries=3, base_delay=0.001, max_delay=0.01)
    assert result.status_code == 200
    assert calls == 1


async def test_retries_then_succeeds(monkeypatch) -> None:
    async def _no_sleep(*a, **k):
        return None

    monkeypatch.setattr("app.core.retry.asyncio.sleep", _no_sleep)
    calls = 0
    metrics = RequestMetrics()

    async def fn():
        nonlocal calls
        calls += 1
        if calls < 3:
            return _FakeResponse(502)
        return _FakeResponse(200)

    result = await retry_async(
        fn, max_retries=5, base_delay=0.001, max_delay=0.01, metrics=metrics
    )
    assert result.status_code == 200
    assert calls == 3
    assert metrics.retries == 2


async def test_exhausts_and_raises(monkeypatch) -> None:
    async def _no_sleep(*a, **k):
        return None

    monkeypatch.setattr("app.core.retry.asyncio.sleep", _no_sleep)
    metrics = RequestMetrics()

    async def fn():
        return _FakeResponse(500)

    with pytest.raises(RetryExhaustedError):
        await retry_async(
            fn, max_retries=2, base_delay=0.001, max_delay=0.01, metrics=metrics
        )
    # 3 requests attempted (initial + 2 retries); each 500 counted as a retry.
    assert metrics.retries == 3


async def test_non_retryable_status_passes_through(monkeypatch) -> None:
    async def _no_sleep(*a, **k):
        return None

    monkeypatch.setattr("app.core.retry.asyncio.sleep", _no_sleep)
    calls = 0

    async def fn():
        nonlocal calls
        calls += 1
        return _FakeResponse(400)

    result = await retry_async(fn, max_retries=3, base_delay=0.001, max_delay=0.01)
    assert result.status_code == 400
    assert calls == 1


async def test_network_exception_retried(monkeypatch) -> None:
    async def _no_sleep(*a, **k):
        return None

    monkeypatch.setattr("app.core.retry.asyncio.sleep", _no_sleep)
    calls = 0

    async def fn():
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ConnectError("reset")
        return _FakeResponse(200)

    result = await retry_async(fn, max_retries=3, base_delay=0.001, max_delay=0.01)
    assert result.status_code == 200
    assert calls == 2


async def test_retry_after_respected(monkeypatch) -> None:
    sleeps: list[float] = []

    async def record_sleep(seconds):
        sleeps.append(seconds)

    monkeypatch.setattr("app.core.retry.asyncio.sleep", record_sleep)
    calls = 0

    async def fn():
        nonlocal calls
        calls += 1
        if calls == 1:
            return _FakeResponse(429, {"retry-after": "3"})
        return _FakeResponse(200)

    # Cap must be large enough that Retry-After (3s) is honored, not clamped.
    await retry_async(fn, max_retries=3, base_delay=0.001, max_delay=100.0)
    assert sleeps == [3.0]


async def test_backoff_grows_exponentially(monkeypatch) -> None:
    sleeps: list[float] = []

    async def record_sleep(seconds):
        sleeps.append(seconds)

    monkeypatch.setattr("app.core.retry.asyncio.sleep", record_sleep)

    async def fn():
        return _FakeResponse(503)

    with pytest.raises(RetryExhaustedError):
        await retry_async(
            fn, max_retries=3, base_delay=1.0, max_delay=100.0, retryable_statuses={503}
        )
    # attempt 0 -> delay base*2^0=1, attempt 1 -> 2, attempt 2 -> 4 (with jitter >= base)
    assert len(sleeps) == 3
    assert 1.0 <= sleeps[0] < 2.0
    assert 2.0 <= sleeps[1] < 4.0
    assert 4.0 <= sleeps[2] < 8.0


def test_metrics_p95() -> None:
    metrics = RequestMetrics()
    for i in range(100):
        metrics.record_latency(i / 100.0)
    p95 = metrics.p95_latency()
    assert p95 is not None and p95 >= 0.94
    assert metrics.avg_latency() is not None


def test_http_response_helper() -> None:
    resp = HttpResponse(200, {"Retry-After": "5"}, "{}")
    assert resp.header("retry-after") == "5"
    assert resp.json() == {}