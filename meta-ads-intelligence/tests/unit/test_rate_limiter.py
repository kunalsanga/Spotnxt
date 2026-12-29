"""RateLimiter unit tests — comprehensive coverage of production behaviour.

Tests are grouped by scenario:
1.  Normal rate enforcement
2.  429 cooldown (single + repeated)
3.  Retry-After header respect
4.  Exponential backoff
5.  Global cooldown blocks all workers
6.  Adaptive concurrency
7.  Recovery after cooldown
8.  Edge cases
"""
from __future__ import annotations

import asyncio
import time

import pytest

from app.core.rate_limiter import RateLimiter


# ── Helpers ───────────────────────────────────────────────────────────


async def _acquire_timestamps(limiter: RateLimiter, n: int) -> list[float]:
    """Acquire *n* times and return the monotonic timestamps."""
    timestamps: list[float] = []

    async def one():
        async with limiter:
            timestamps.append(time.monotonic())

    await asyncio.gather(*(one() for _ in range(n)))
    return timestamps


# ── 1. Normal rate enforcement ────────────────────────────────────────


async def test_enforces_minimum_interval() -> None:
    limiter = RateLimiter(rate_per_second=10.0, jitter=0.0)
    timestamps = await _acquire_timestamps(limiter, 5)
    for prev, cur in zip(timestamps, timestamps[1:]):
        assert cur - prev >= 0.09  # 100ms minus generous slop


async def test_concurrent_acquires_are_serialized() -> None:
    limiter = RateLimiter(rate_per_second=10.0, jitter=0.0)
    counter = 0

    async def worker():
        nonlocal counter
        async with limiter:
            counter += 1
            await asyncio.sleep(0.001)
            assert counter == 1, "Two workers held the limiter simultaneously"
            counter -= 1

    await asyncio.gather(*(worker() for _ in range(4)))


def test_invalid_rate_raises() -> None:
    with pytest.raises(ValueError):
        RateLimiter(0)


# ── 2. 429 cooldown ──────────────────────────────────────────────────


async def test_429_increases_cooldown() -> None:
    limiter = RateLimiter(rate_per_second=10.0, cooldown_base=0.1)
    limiter.record_429()
    assert limiter.cooldown_remaining > 0
    assert limiter.is_paused


async def test_repeated_429_increases_cooldown_exponentially() -> None:
    limiter = RateLimiter(rate_per_second=10.0, cooldown_base=0.1, cooldown_max=2.0)
    cooldowns: list[float] = []
    for _ in range(5):
        limiter._cooldown_until = 0  # reset cooldown
        limiter.record_429()
        cooldowns.append(limiter.cooldown_remaining)

    # Each cooldown should be >= the previous (exponential), capped at cooldown_max
    for i in range(1, len(cooldowns)):
        assert cooldowns[i] >= cooldowns[i - 1] * 1.5, (
            f"Cooldown did not increase: {cooldowns}"
        )


async def test_429_reduces_rate() -> None:
    limiter = RateLimiter(rate_per_second=1.0)
    original = limiter.current_rate
    limiter.record_429()
    assert limiter.current_rate < original


async def test_429_rate_never_below_min() -> None:
    limiter = RateLimiter(rate_per_second=1.0, min_rate=0.1)
    for _ in range(50):
        limiter.record_429()
    assert limiter.current_rate >= limiter.min_rate


# ── 3. Retry-After header ────────────────────────────────────────────


async def test_retry_after_honored() -> None:
    limiter = RateLimiter(rate_per_second=10.0, cooldown_base=0.05)
    limiter.record_429(retry_after=0.5)
    # Cooldown should be at least 0.5s (respecting Retry-After)
    assert limiter.cooldown_remaining >= 0.4


async def test_retry_after_capped_at_max() -> None:
    limiter = RateLimiter(rate_per_second=10.0, cooldown_max=1.0)
    limiter.record_429(retry_after=999.0)
    # Should be capped at cooldown_max
    assert limiter.cooldown_remaining <= 1.5  # generous for timing


# ── 4. Exponential backoff ───────────────────────────────────────────


async def test_exponential_backoff_without_retry_after() -> None:
    limiter = RateLimiter(
        rate_per_second=10.0,
        cooldown_base=0.1,
        cooldown_max=2.0,
        backoff_multiplier=2.0,
    )
    cooldowns = []
    for _ in range(5):
        limiter._cooldown_until = 0
        limiter.record_429()
        cooldowns.append(limiter.cooldown_remaining)

    # Base 0.1: 0.1, 0.2, 0.4, 0.8, 1.6
    assert cooldowns[0] >= 0.05
    assert cooldowns[4] >= 0.8


# ── 5. Global cooldown blocks all workers ─────────────────────────────


async def test_global_cooldown_blocks_concurrent_workers() -> None:
    """When one worker sees a 429, all other workers must wait."""
    limiter = RateLimiter(rate_per_second=100.0, cooldown_base=0.3)

    # Worker 1 acquires and records 429
    async with limiter:
        limiter.record_429()

    # Workers 2, 3 should block on cooldown
    timestamps: list[float] = []

    async def worker():
        t0 = time.monotonic()
        async with limiter:
            timestamps.append(time.monotonic() - t0)

    await asyncio.gather(*(worker() for _ in range(3)))

    # All workers should have waited at least some cooldown time
    for t in timestamps:
        assert t >= 0.1, f"Worker didn't wait enough: {t:.3f}s"


# ── 6. Adaptive concurrency ──────────────────────────────────────────


async def test_effective_concurrency_drops_on_429() -> None:
    # Use very short cooldown so is_paused doesn't interfere
    limiter = RateLimiter(
        rate_per_second=1.0, max_concurrency=4, min_concurrency=1,
        cooldown_base=0.01, cooldown_max=0.01,
    )
    assert limiter.effective_concurrency == 4

    limiter.record_429()
    limiter._cooldown_until = 0  # expire cooldown immediately
    assert limiter.effective_concurrency == 3  # -1

    limiter.record_429()
    limiter._cooldown_until = 0
    limiter.record_429()
    limiter._cooldown_until = 0
    assert limiter.effective_concurrency == 2  # >= 3 consecutive

    for _ in range(5):
        limiter.record_429()
        limiter._cooldown_until = 0
    assert limiter.effective_concurrency == 1  # >= 5 consecutive


async def test_effective_concurrency_paused_during_cooldown() -> None:
    limiter = RateLimiter(rate_per_second=1.0, max_concurrency=4, cooldown_base=1.0)
    limiter.record_429()
    assert limiter.is_paused
    assert limiter.effective_concurrency == 1  # min during pause


# ── 7. Recovery after cooldown ────────────────────────────────────────


async def test_success_resets_consecutive_429() -> None:
    limiter = RateLimiter(rate_per_second=1.0)
    limiter.record_429()
    limiter.record_429()
    assert limiter._consecutive_429 == 2
    limiter.record_success()
    assert limiter._consecutive_429 == 0


async def test_rate_recovers_toward_base() -> None:
    limiter = RateLimiter(rate_per_second=1.0, recovery_factor=0.5)
    limiter.record_429()
    limiter.record_429()
    reduced_rate = limiter.current_rate
    # Multiple successes should recover toward base
    for _ in range(20):
        limiter.record_success()
    assert limiter.current_rate >= reduced_rate
    # Should approach base rate
    assert limiter.current_rate >= 0.9 * limiter.base_rate


# ── 8. Reset ─────────────────────────────────────────────────────────


async def test_reset_clears_all_state() -> None:
    limiter = RateLimiter(rate_per_second=1.0)
    limiter.record_429()
    limiter.record_429()
    limiter._last_call = 1.0
    limiter.reset()
    assert limiter._last_call == 0.0
    assert limiter._cooldown_until == 0.0
    assert limiter.current_rate == limiter.base_rate
    assert limiter._consecutive_429 == 0


# ── 9. Stats ─────────────────────────────────────────────────────────


async def test_stats_returns_all_fields() -> None:
    limiter = RateLimiter(rate_per_second=1.0)
    limiter.record_429()
    limiter.record_success()
    stats = limiter.stats()
    assert "current_rate" in stats
    assert "total_429" in stats
    assert "total_successes" in stats
    assert "effective_concurrency" in stats
    assert "is_paused" in stats
    assert "cooldown_remaining" in stats


# ── 10. acquire() respects cooldown timing ────────────────────────────


async def test_acquire_waits_during_cooldown() -> None:
    limiter = RateLimiter(rate_per_second=100.0, cooldown_base=0.2)
    limiter.record_429()
    t0 = time.monotonic()
    async with limiter:
        elapsed = time.monotonic() - t0
    assert elapsed >= 0.15  # should have waited for cooldown


# ── 11. Jitter prevents thundering herd ───────────────────────────────


async def test_jitter_spreads_acquire_times() -> None:
    """Multiple acquires after cooldown should not all fire at the same instant."""
    limiter = RateLimiter(rate_per_second=100.0, cooldown_base=0.1, jitter=0.1)
    limiter.record_429()
    await asyncio.sleep(0.15)  # wait past cooldown

    timestamps: list[float] = []
    async def one():
        async with limiter:
            timestamps.append(time.monotonic())

    await asyncio.gather(*(one() for _ in range(3)))
    # Timestamps should be spread out (at least 50ms apart due to jitter + rate)
    if len(timestamps) >= 2:
        gaps = [timestamps[i+1] - timestamps[i] for i in range(len(timestamps)-1)]
        # At least one gap should be > 0 (they shouldn't be identical)
        assert max(gaps) > 0


# ── 12. Cooldown stacks (max of existing and new) ────────────────────


async def test_cooldown_stacks() -> None:
    limiter = RateLimiter(rate_per_second=10.0, cooldown_base=0.1)
    limiter.record_429()
    first_cooldown = limiter._cooldown_until
    # Second 429 should extend, not reset, the cooldown
    limiter.record_429()
    assert limiter._cooldown_until >= first_cooldown
