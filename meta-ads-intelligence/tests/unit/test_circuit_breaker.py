"""CircuitBreaker unit tests."""
from __future__ import annotations

import pytest

from app.core.circuit_breaker import CircuitBreaker, CircuitOpenError, CircuitState


async def test_closed_success_resets_failures() -> None:
    breaker = CircuitBreaker(fail_threshold=3, cooldown=0.05)
    await breaker.call(_ok())
    with pytest.raises(RuntimeError):
        await breaker.call(_fail())
    assert breaker.consecutive_failures == 1
    await breaker.call(_ok())
    assert breaker.consecutive_failures == 0
    assert breaker.state == CircuitState.CLOSED


async def test_opens_after_threshold() -> None:
    breaker = CircuitBreaker(fail_threshold=3, cooldown=0.05)
    for _ in range(3):
        with pytest.raises(RuntimeError):
            await breaker.call(_fail())
    assert breaker.state == CircuitState.OPEN
    with pytest.raises(CircuitOpenError):
        await breaker.call(_ok())


async def test_half_open_probe_recloses() -> None:
    breaker = CircuitBreaker(fail_threshold=2, cooldown=0.05, half_open_max_probes=1)
    for _ in range(2):
        with pytest.raises(RuntimeError):
            await breaker.call(_fail())
    assert breaker.state == CircuitState.OPEN

    import asyncio

    await asyncio.sleep(0.06)  # past cooldown
    await breaker.call(_ok())  # probe succeeds
    assert breaker.state == CircuitState.CLOSED


async def test_half_open_probe_failure_reopens() -> None:
    breaker = CircuitBreaker(fail_threshold=2, cooldown=0.05)
    for _ in range(2):
        with pytest.raises(RuntimeError):
            await breaker.call(_fail())

    import asyncio

    await asyncio.sleep(0.06)
    with pytest.raises(RuntimeError):
        await breaker.call(_fail())  # probe fails
    assert breaker.state == CircuitState.OPEN


async def test_reset() -> None:
    breaker = CircuitBreaker(fail_threshold=1, cooldown=0.05)
    with pytest.raises(RuntimeError):
        await breaker.call(_fail())
    assert breaker.state == CircuitState.OPEN
    breaker.reset()
    assert breaker.state == CircuitState.CLOSED
    assert breaker.consecutive_failures == 0


def _ok():
    async def _inner():
        return "ok"

    return _inner


def _fail():
    async def _inner():
        raise RuntimeError("boom")

    return _inner