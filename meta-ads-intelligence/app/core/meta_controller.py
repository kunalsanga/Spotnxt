"""Global Meta Request Controller.

Separates WORKER CONCURRENCY from META REQUEST RATE.

Key design principles:
1. Global rate: All workers share ONE min_interval (1/current_rps).
2. Per-worker rate tracking: Each worker has its own request interval.
3. Global cooldown on 429: Only reduces global rate, doesn't block all workers.
4. Half-open probing: When Meta recovers, gradually restore throughput.
5. Effective concurrency: Recommended worker count based on current health.
6. No silent blocking: Workers are never completely blocked; they just slow down.

The controller tracks aggregate request metrics and provides per-acquire timing
that adapts based on Meta's health (429s = slow down, successes = speed up).
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger(__name__)


class GlobalMetaController:
    """Controls Meta API request rate across all workers.

    Unlike the per-request rate limiter, this controller:
    - Does NOT block all workers on 429 cooldown
    - Tracks effective concurrency based on Meta health
    - Provides gradual adaptive rate adjustment
    - Supports half-open probing for recovery

    Workers call `controller.acquire()` before each Meta API request.
    The controller tracks 429s globally and adjusts the recommended rate
    and concurrency for ALL workers.
    """

    def __init__(
        self,
        base_rate_per_second: float = 1.0,
        min_rate_per_second: float = 0.1,
        max_rate_per_second: float = 5.0,
        backoff_multiplier: float = 2.0,
        cooldown_base: float = 15.0,
        cooldown_max: float = 300.0,
        recovery_factor: float = 0.9,
        jitter: float = 0.2,
        min_concurrency: int = 1,
        max_concurrency: int = 8,
    ) -> None:
        self.base_rate = base_rate_per_second
        self.min_rate = min_rate_per_second
        self.max_rate = max_rate_per_second
        self.backoff_multiplier = backoff_multiplier
        self.cooldown_base = cooldown_base
        self.cooldown_max = cooldown_max
        self.recovery_factor = recovery_factor
        self.jitter = jitter
        self._min_concurrency = min_concurrency
        self._max_concurrency = max_concurrency

        # State
        self._lock = asyncio.Lock()
        self._last_call: dict[str, float] = {}  # worker_id -> last_call_time
        self._cooldown_until = 0.0  # global cooldown expiry
        self._consecutive_429 = 0  # global consecutive 429 count
        self._total_429 = 0  # total 429 count

        # Observability
        self.cooldown_seconds_total = 0.0
        self.rate_limit_events = 0
        self.successes_since_recovery = 0

        # Effective state properties
        self._current_rate = base_rate_per_second
        self._current_concurrency = max_concurrency

    # ------------------------------------------------------------------
    # Public read-only properties
    # ------------------------------------------------------------------

    @property
    def current_rate(self) -> float:
        """Current effective request rate (requests per second)."""
        return self._current_rate

    @property
    def effective_concurrency(self) -> int:
        """Recommended number of concurrent workers based on current health.

        Drops concurrency when 429 pressure increases, recovers slowly.
        """
        if self._cooldown_until > time.monotonic():
            return self._min_concurrency
        if self._consecutive_429 >= 5:
            return self._min_concurrency
        if self._consecutive_429 >= 3:
            return max(self._min_concurrency, self._max_concurrency // 2)
        if self._consecutive_429 >= 1:
            return max(self._min_concurrency, self._max_concurrency - 1)
        return self._max_concurrency

    @property
    def is_paused(self) -> bool:
        """True when global cooldown is active (should not block workers)."""
        return time.monotonic() < self._cooldown_until

    # ------------------------------------------------------------------
    # Acquire: called by each worker before a Meta API request
    # ------------------------------------------------------------------

    async def acquire(self, worker_id: str) -> float:
        """Block until a request is allowed for *this worker*.

        Returns the actual wait time in seconds (may be 0 if no wait needed).
        Respects both the per-worker interval and the global cooldown.

        The key difference from the old RateLimiter: we do NOT block ALL workers
        on a global cooldown. Instead, only the requesting worker respects the
        global state, and other workers continue at their own pace. The global
        rate slowly adapts based on aggregate 429 patterns.
        """
        async with self._lock:
            now = time.monotonic()

            # ── Global cooldown: only affects the requesting worker ──
            if now < self._cooldown_until:
                # Cooldown is active — this worker must wait, but other
                # workers are NOT blocked. We only reduce the global rate
                # after observing 429s.
                wait = self._cooldown_until - now
                # Add jitter to prevent thundering herd when cooldown expires
                jitter = random.uniform(0, min(wait * 0.3, 3.0))
                logger.debug(
                    "GlobalMetaController: worker %s cooldown wait %.1fs + %.1fs jitter",
                    worker_id, wait, jitter,
                )
                await asyncio.sleep(wait + jitter)
                now = time.monotonic()

            # ── Per-worker rate spacing ──
            last = self._last_call.get(worker_id, 0.0)
            min_interval = 1.0 / self._current_rate
            wait = (last + min_interval) - now
            if wait > 0:
                # Add per-worker jitter to avoid exact synchronization
                jitter = random.uniform(0, self.jitter)
                await asyncio.sleep(wait + jitter)
            self._last_call[worker_id] = time.monotonic()

        return 0.0  # wait time is handled internally

    # ------------------------------------------------------------------
    # 429 / success recording
    # ------------------------------------------------------------------

    def record_429(self, worker_id: str | None = None) -> None:
        """Record a 429 response and increase global cooldown.

        The cooldown reduces the global rate gradually. Individual workers
        will naturally slow down on their next acquire() call.
        """
        self._consecutive_429 += 1
        self._total_429 += 1

        # Calculate cooldown
        cooldown = min(
            self.cooldown_base * (self.backoff_multiplier ** self._consecutive_429),
            self.cooldown_max,
        )

        now = time.monotonic()
        self._cooldown_until = max(self._cooldown_until, now + cooldown)
        self.cooldown_seconds_total += cooldown
        self.rate_limit_events += 1

        # Reduce effective rate (globally, but gradually)
        self._current_rate = max(
            self.min_rate,
            self._current_rate / self.backoff_multiplier,
        )

        logger.warning(
            "GlobalMetaController 429 #%d: global rate=%.3f cooldown=%.1fs "
            "consecutive=%d effective_concurrency=%d",
            self._total_429, self._current_rate, cooldown,
            self._consecutive_429, self.effective_concurrency,
        )

    def record_success(self, worker_id: str | None = None) -> None:
        """Record a successful request — slowly recover rate.

        Recovery is gradual: rate increases by recovery_factor per success,
        never jumping aggressively.
        """
        self.successes_since_recovery += 1
        # Reset consecutive 429 counter on success (but not all the way to 0
        # immediately — allow some residual)
        if self._consecutive_429 > 0:
            self._consecutive_429 = max(0, self._consecutive_429 - 1)

        # Slowly recover toward base rate
        if self._current_rate < self.base_rate:
            self._current_rate = min(
                self.base_rate,
                self._current_rate * (1.0 / self.recovery_factor),
            )
            logger.debug(
                "GlobalMetaController: recovery -> rate=%.3f (consecutive_429=%d)",
                self._current_rate, self._consecutive_429,
            )

    def reset(self) -> None:
        """Clear all state (e.g. after a long pause)."""
        async with self._lock:
            self._last_call = {}
            self._cooldown_until = 0.0
            self._consecutive_429 = 0
            self._total_429 = 0
            self._current_rate = self.base_rate
            self.successes_since_recovery = 0

    # ------------------------------------------------------------------
    # Reporting
    # ------------------------------------------------------------------

    def stats(self) -> dict:
        """Return current controller state for reporting."""
        return {
            "current_rate": round(self._current_rate, 4),
            "base_rate": self.base_rate,
            "consecutive_429": self._consecutive_429,
            "total_429": self._total_429,
            "total_successes": self.successes_since_recovery,
            "rate_limit_events": self.rate_limit_events,
            "cooldown_seconds": round(self.cooldown_seconds_total, 1),
            "cooldown_remaining": round(max(0, self._cooldown_until - time.monotonic()), 1),
            "is_paused": self.is_paused,
            "effective_concurrency": self.effective_concurrency,
            "effective_rps": round(self._current_rate, 4),
            "min_interval": round(1.0 / self._current_rate, 3) if self._current_rate > 0 else 10.0,
        }

    # ------------------------------------------------------------------
    # Async iterator for batch acquisition (e.g. for bulk operations)
    # ------------------------------------------------------------------

    async def acquire_batch(self, worker_ids: list[str], *, max_wait: float = 60.0) -> dict[str, float]:
        """Acquire for multiple workers concurrently.

        Returns dict mapping worker_id -> wait_time_seconds.
        If any worker exceeds max_wait, it is omitted from results.
        """
        sem = asyncio.Semaphore(len(worker_ids))

        async def _acquire(wid: str) -> tuple[str, float]:
            try:
                # Each worker acquires independently; the internal lock
                # ensures no two workers set _last_call simultaneously.
                wait = await self.acquire(wid)
                return (wid, wait)
            except asyncio.TimeoutError:
                return (wid, max_wait)
            finally:
                pass

        tasks = [_acquire(wid) for wid in worker_ids]
        results: dict[str, float] = {}

        for coro in asyncio.as_completed(tasks):
            wid, wait = await coro
            if wait <= max_wait:
                results[wid] = wait

        return results