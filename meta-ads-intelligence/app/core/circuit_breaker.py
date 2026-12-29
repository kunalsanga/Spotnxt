"""Async circuit breaker for preventing request storms against failing endpoints.

States:
    CLOSED  (normal) → OPEN (after N consecutive failures) →
    HALF_OPEN (after cooldown, probe requests) →
    CLOSED (if probes succeed) or OPEN (if probe fails)

The circuit breaker works alongside the rate limiter:
    - Rate limiter handles 429s with adaptive cooldown
    - Circuit breaker handles repeated transport/endpoint failures
    - When both trip, the collector fully pauses until recovery
"""
from __future__ import annotations

import asyncio
import logging
import time
from enum import Enum

logger = logging.getLogger(__name__)


class CircuitState(str, Enum):
    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"


class CircuitOpenError(Exception):
    """Raised when a call is rejected because the circuit is open."""

    def __init__(self, message: str = "Circuit breaker is open", retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class CircuitBreaker:
    """Tracks consecutive failures and opens when the threshold is hit.

    Args:
        fail_threshold: Number of consecutive failures before opening.
        cooldown: Seconds to wait before half-open probe.
        half_open_max_probes: Number of successful probes to close.
        name: Identifier for logging.
    """

    def __init__(
        self,
        fail_threshold: int = 5,
        cooldown: float = 30.0,
        half_open_max_probes: int = 3,
        name: str = "default",
    ) -> None:
        self.fail_threshold = fail_threshold
        self.cooldown = cooldown
        self.half_open_max_probes = half_open_max_probes
        self.name = name
        self.state = CircuitState.CLOSED
        self._consecutive_failures = 0
        self._opened_at: float | None = None
        self._half_open_probes = 0
        self._lock = asyncio.Lock()
        # Lifecycle counters for observability (TASK 6).
        self.open_count = 0
        self.recovery_count = 0

    @property
    def consecutive_failures(self) -> int:
        return self._consecutive_failures

    def stats(self) -> dict:
        """Return circuit state for reporting."""
        return {
            "state": self.state.value,
            "consecutive_failures": self._consecutive_failures,
            "cooldown_remaining": round(self.cooldown_remaining, 1),
            "open_count": self.open_count,
            "recovery_count": self.recovery_count,
            "half_open_probes": self._half_open_probes,
        }

    def is_open(self) -> bool:
        return self.state == CircuitState.OPEN

    @property
    def cooldown_remaining(self) -> float:
        """Seconds remaining before the circuit can half-open."""
        if self.state != CircuitState.OPEN or self._opened_at is None:
            return 0.0
        elapsed = time.monotonic() - self._opened_at
        return max(0.0, self.cooldown - elapsed)

    async def call(self, fn) -> object:
        """Execute ``fn`` under circuit protection.

        ``fn`` is an awaitable. Any exception counts as a failure;
        success resets the failure counter.
        """
        async with self._lock:
            if self.state == CircuitState.OPEN:
                if self._opened_at is not None and (time.monotonic() - self._opened_at) >= self.cooldown:
                    self.state = CircuitState.HALF_OPEN
                    self._half_open_probes = 0
                    logger.info("Circuit %s: OPEN -> HALF_OPEN (probe)", self.name)
                else:
                    remaining = self.cooldown_remaining
                    raise CircuitOpenError(
                        f"Circuit {self.name} is OPEN (cooldown remaining: {remaining:.1f}s)",
                        retry_after=remaining,
                    )

        try:
            result = await fn()
        except Exception as exc:
            await self._record_failure()
            raise
        await self._record_success()
        return result

    async def _record_failure(self) -> None:
        async with self._lock:
            self._consecutive_failures += 1
            if self.state == CircuitState.HALF_OPEN:
                # Probe failed — reopen
                self.state = CircuitState.OPEN
                self._opened_at = time.monotonic()
                self.open_count += 1
                logger.warning(
                    "Circuit %s: HALF_OPEN -> OPEN (probe failed, %d consecutive failures)",
                    self.name, self._consecutive_failures,
                )
            elif self._consecutive_failures >= self.fail_threshold:
                self.state = CircuitState.OPEN
                self._opened_at = time.monotonic()
                self.open_count += 1
                logger.warning(
                    "Circuit %s: CLOSED -> OPEN after %d consecutive failures",
                    self.name, self._consecutive_failures,
                )

    async def _record_success(self) -> None:
        async with self._lock:
            self._consecutive_failures = 0
            if self.state == CircuitState.HALF_OPEN:
                self._half_open_probes += 1
                if self._half_open_probes >= self.half_open_max_probes:
                    self.state = CircuitState.CLOSED
                    self.recovery_count += 1
                    logger.info(
                        "Circuit %s: HALF_OPEN -> CLOSED (%d successful probes)",
                        self.name, self._half_open_probes,
                    )

    def reset(self) -> None:
        """Reset circuit to closed state (lifecycle counters are preserved)."""
        self.state = CircuitState.CLOSED
        self._consecutive_failures = 0
        self._opened_at = None
        self._half_open_probes = 0
