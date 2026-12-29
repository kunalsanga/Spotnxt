"""Async retry helper with exponential backoff + jitter.

Retries transient failures: HTTP 429/500/502/503/504, network timeouts,
connection resets. Respects ``Retry-After`` when present. Records
counters into an optional :class:`RequestMetrics` object so benchmarks
and dashboards can report retries/429s/403s.
"""
from __future__ import annotations

import asyncio
import logging
import random
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

import httpx

logger = logging.getLogger(__name__)

RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}

RETRYABLE_EXCEPTIONS = (
    httpx.TimeoutException,
    httpx.ConnectError,
    httpx.ConnectTimeout,
    httpx.ReadTimeout,
    httpx.WriteTimeout,
    httpx.PoolTimeout,
    httpx.RemoteProtocolError,
    httpx.NetworkError,
)


class RetryExhaustedError(Exception):
    """Raised when all retry attempts are exhausted."""

    def __init__(self, message: str, last_error: Exception | None = None):
        super().__init__(message)
        self.last_error = last_error


@dataclass
class RequestMetrics:
    """Lightweight counters/latency sample for requests through a source."""

    requests: int = 0
    retries: int = 0
    http_429: int = 0
    http_403: int = 0
    other_errors: int = 0
    # Rate-limit / circuit observability (TASK 6)
    rate_limit_events: int = 0
    cooldown_seconds: float = 0.0
    circuit_open_count: int = 0
    circuit_recovery_count: int = 0
    # Durations of successful HTTP requests (seconds) - bounded sample.
    latencies: list[float] = field(default_factory=list)
    max_latency_samples: int = 200_000

    def record_latency(self, seconds: float) -> None:
        if len(self.latencies) < self.max_latency_samples:
            self.latencies.append(seconds)

    def p95_latency(self) -> float | None:
        if not self.latencies:
            return None
        ordered = sorted(self.latencies)
        idx = min(len(ordered) - 1, int(len(ordered) * 0.95))
        return ordered[idx]

    def avg_latency(self) -> float | None:
        if not self.latencies:
            return None
        return sum(self.latencies) / len(self.latencies)


async def retry_async(
    fn: Callable[[], Awaitable[object]],
    *,
    max_retries: int = 3,
    base_delay: float = 2.0,
    max_delay: float = 60.0,
    retryable_statuses: set[int] | None = None,
    metrics: RequestMetrics | None = None,
) -> object:
    """Call ``fn`` (an awaitable returning an object with ``status_code``,
    ``headers`` and a ``status_text``-ish attribute) retrying transient
    failures with exponential backoff + jitter.

    ``fn`` is expected to return an HTTP-like response object. On network
    exceptions (httpx transports), the call is retried as well.
    """
    retryable = retryable_statuses or RETRYABLE_STATUS_CODES
    attempt = 0
    last_error: Exception | None = None

    while True:
        try:
            response = await fn()
            status = int(getattr(response, "status_code", 0))
            if status in retryable:
                if metrics is not None:
                    metrics.retries += 1
                    if status == 429:
                        metrics.http_429 += 1
                if attempt >= max_retries:
                    raise RetryExhaustedError(
                        f"Request failed after {attempt + 1} attempts (status {status})",
                        last_error,
                    )
                delay = _backoff_delay(status, attempt, base_delay, max_delay, response)
                logger.warning("Retrying request (attempt %d) after %.1fs (status %d)",
                               attempt + 1, delay, status)
                await asyncio.sleep(delay)
                attempt += 1
                continue
            return response
        except RETRYABLE_EXCEPTIONS as exc:
            last_error = exc
            if metrics is not None:
                metrics.retries += 1
                metrics.other_errors += 1
            if attempt >= max_retries:
                raise RetryExhaustedError(
                    f"Request failed after {attempt + 1} attempts: {exc}", exc
                ) from exc
            delay = _backoff_delay(None, attempt, base_delay, max_delay, None)
            logger.warning("Retrying request (attempt %d) after %.1fs (%s)",
                           attempt + 1, delay, exc)
            await asyncio.sleep(delay)
            attempt += 1


def _backoff_delay(status: int | None, attempt: int, base: float, cap: float,
                   response) -> float:
    """Exponential backoff with jitter. Respects Retry-After on 429/503."""
    if response is not None:
        retry_after = _parse_retry_after(response)
        if retry_after is not None:
            return min(retry_after, cap * 4)
    raw = base * (2 ** attempt)
    jittered = raw + random.uniform(0, min(raw, base))  # full jitter-ish
    return min(jittered, cap)


def _parse_retry_after(response) -> float | None:
    try:
        headers = getattr(response, "headers", None)
        if not headers:
            return None
        value = headers.get("retry-after") or headers.get("Retry-After")
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


class Timer:
    """Simple context manager timing helper."""

    def __init__(self) -> None:
        self.start = 0.0
        self.elapsed = 0.0

    def __enter__(self) -> "Timer":
        self.start = time.perf_counter()
        return self

    def __exit__(self, *exc) -> None:
        self.elapsed = time.perf_counter() - self.start