"""Production-grade adaptive async rate limiter with global cooldown.

Design:
    1. **Global rate**: All workers share ONE min_interval (1/current_rps).
    2. **Global cooldown**: On 429, ALL workers block until cooldown expires.
       The cooldown_until is checked on every acquire — not just the one
       that saw the 429.
    3. **Adaptive concurrency**: On repeated 429s the caller can read
       ``effective_concurrency`` and reduce its worker pool.
    4. **Recovery**: Rate slowly recovers toward base_rate after sustained
       success, but never jumps aggressively.

Usage::

    limiter = RateLimiter(rate_per_second=0.5, min_concurrency=1, max_concurrency=4)
    async with limiter:
        await client.get(...)

    # After a 429:
    limiter.record_429(retry_after=30.0)

    # To scale workers:
    concurrency = limiter.effective_concurrency
"""
from __future__ import annotations

import asyncio
import logging
import random
import time

logger = logging.getLogger(__name__)


class RateLimiter:
    """Ensures at most ``rate_per_second`` requests are issued globally.

    Key properties:
    - ``effective_concurrency``: recommended worker count (caller should
      respect this).
    - ``cooldown_remaining``: seconds until the global cooldown expires.
    - ``is_paused``: True when global cooldown is active.
    """

    def __init__(
        self,
        rate_per_second: float,
        jitter: float = 0.2,
        min_rate: float = 0.05,
        max_rate: float = 10.0,
        backoff_multiplier: float = 2.0,
        cooldown_base: float = 15.0,
        cooldown_max: float = 300.0,
        recovery_factor: float = 0.9,
        min_concurrency: int = 1,
        max_concurrency: int = 4,
    ) -> None:
        if rate_per_second <= 0:
            raise ValueError("rate_per_second must be > 0")
        self.base_rate = rate_per_second
        self.current_rate = rate_per_second
        self.min_rate = min_rate
        self.max_rate = max_rate
        self.backoff_multiplier = backoff_multiplier
        self.cooldown_base = cooldown_base
        self.cooldown_max = cooldown_max
        self.recovery_factor = recovery_factor
        self.jitter = jitter

        # Concurrency bounds
        self._min_concurrency = min_concurrency
        self._max_concurrency = max_concurrency

        # State
        self._lock = asyncio.Lock()
        self._last_call = 0.0
        self._cooldown_until = 0.0
        self._consecutive_429 = 0
        self._total_429 = 0
        # Cumulative observability (TASK 6)
        self.cooldown_seconds_total = 0.0
        self.rate_limit_events = 0

    # ------------------------------------------------------------------
    # Public read-only properties
    # ------------------------------------------------------------------

    @property
    def min_interval(self) -> float:
        """Minimum seconds between requests (based on current_rate)."""
        return 1.0 / self.current_rate if self.current_rate > 0 else 10.0

    @property
    def current_interval(self) -> float:
        """Seconds until next request is allowed (cooldown or min_interval)."""
        remaining = self.cooldown_remaining
        if remaining > 0:
            return remaining
        return self.min_interval

    @property
    def cooldown_remaining(self) -> float:
        """Seconds remaining on the global cooldown (0 if not active)."""
        remaining = self._cooldown_until - time.monotonic()
        return max(0.0, remaining)

    @property
    def is_paused(self) -> bool:
        """True when the global cooldown is active."""
        return time.monotonic() < self._cooldown_until

    @property
    def effective_concurrency(self) -> int:
        """Recommended number of concurrent workers based on current health.

        Drops concurrency when 429 pressure increases, recovers slowly.
        """
        if self.is_paused:
            return self._min_concurrency
        if self._consecutive_429 >= 5:
            return self._min_concurrency
        if self._consecutive_429 >= 3:
            return max(self._min_concurrency, self._max_concurrency // 2)
        if self._consecutive_429 >= 1:
            return max(self._min_concurrency, self._max_concurrency - 1)
        return self._max_concurrency

    # ------------------------------------------------------------------
    # Async context manager
    # ------------------------------------------------------------------

    async def __aenter__(self) -> RateLimiter:
        await self.acquire()
        return self

    async def __aexit__(self, *exc) -> None:
        return None

    async def acquire(self) -> None:
        """Block until a request is allowed.

        Respects both the global cooldown and the per-request interval.
        The lock is held throughout to ensure strict serialization of
        request timing across all workers.
        """
        async with self._lock:
            now = time.monotonic()

            # ── Global cooldown: ALL workers wait ──
            if now < self._cooldown_until:
                wait = self._cooldown_until - now
                # Add jitter to prevent thundering herd on cooldown expiry
                jitter = random.uniform(0, min(wait * 0.3, 3.0))
                logger.debug(
                    "RateLimiter: global cooldown active, waiting %.1fs + %.1fs jitter",
                    wait, jitter,
                )
                await asyncio.sleep(wait + jitter)
                now = time.monotonic()

            # ── Per-request rate spacing ──
            wait = (self._last_call + self.min_interval) - now
            if wait > 0:
                jitter = random.uniform(0, self.jitter)
                await asyncio.sleep(wait + jitter)
            self._last_call = time.monotonic()

    # ------------------------------------------------------------------
    # 429 / success recording
    # ------------------------------------------------------------------

    def record_429(self, retry_after: float | None = None) -> None:
        """Record a 429 response and increase cooldown.

        The cooldown is enforced globally — all workers will be blocked
        on their next acquire().
        """
        self._consecutive_429 += 1
        self._total_429 += 1

        # Calculate cooldown
        if retry_after and retry_after > 0:
            # Honor Meta's Retry-After, but with a minimum floor
            cooldown = max(retry_after, self.cooldown_base)
            cooldown = min(cooldown, self.cooldown_max)
        else:
            # Exponential backoff: 15s, 30s, 60s, 120s, 300s (capped)
            cooldown = min(
                self.cooldown_base * (self.backoff_multiplier ** (self._consecutive_429 - 1)),
                self.cooldown_max,
            )

        now = time.monotonic()
        self._cooldown_until = max(self._cooldown_until, now + cooldown)
        self.cooldown_seconds_total += cooldown
        self.rate_limit_events += 1

        # Reduce effective rate
        self.current_rate = max(
            self.min_rate,
            self.current_rate / self.backoff_multiplier,
        )

        logger.warning(
            "RATE_LIMIT 429 #%d: global cooldown=%.1fs new_rate=%.3f "
            "retry_after=%s consecutive=%d effective_concurrency=%d",
            self._total_429, cooldown, self.current_rate, retry_after,
            self._consecutive_429, self.effective_concurrency,
        )

    def record_success(self) -> None:
        """Record a successful request — slowly recover rate."""
        # Reset consecutive 429 counter on success
        if self._consecutive_429 > 0:
            self._consecutive_429 = 0

        # Slowly recover toward base rate
        if self.current_rate < self.base_rate:
            self.current_rate = min(
                self.base_rate,
                self.current_rate * (1.0 / self.recovery_factor),
            )
            logger.debug("RateLimiter: recovery -> rate=%.3f", self.current_rate)

    def reset(self) -> None:
        """Clear all state (e.g. after a long pause)."""
        self._last_call = 0.0
        self._cooldown_until = 0.0
        self.current_rate = self.base_rate
        self._consecutive_429 = 0

    # ------------------------------------------------------------------
    # Reporting
    # ------------------------------------------------------------------

    def stats(self) -> dict:
        """Return current limiter state for reporting."""
        return {
            "current_rate": round(self.current_rate, 4),
            "base_rate": self.base_rate,
            "consecutive_429": self._consecutive_429,
            "total_429": self._total_429,
            "total_successes": 0,  # computed elsewhere if needed
            "rate_limit_events": self.rate_limit_events,
            "cooldown_seconds": round(self.cooldown_seconds_total, 1),
            "cooldown_remaining": round(self.cooldown_remaining, 1),
            "is_paused": self.is_paused,
            "effective_concurrency": self.effective_concurrency,
            "effective_rps": round(self.current_rate, 4),
            "min_interval": round(self.min_interval, 3),
        }