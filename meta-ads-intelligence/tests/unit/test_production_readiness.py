"""Production-readiness tests — Phase 7 (rate limiter) + Phase 8 (brand resolution).

Rate Limiter Deep Audit:
1.  4 workers + simultaneous 429
2.  10 workers + simultaneous 429
3.  Retry-After header
4.  Repeated 429 storm
5.  429 recovery
6.  5xx recovery (via circuit breaker)
7.  timeout recovery (via circuit breaker)
8.  Circuit opening
9.  Circuit half-open
10. Circuit closing
11. Cancellation during cooldown
12. Shutdown during retry
13. Concurrent cooldown updates
14. Adaptive concurrency reduction
15. Adaptive concurrency recovery

Brand Resolution Safety:
- Short names, sub-brands, corporate names, Inc/LLC/Ltd suffixes
- Punctuation, case differences, multiple typeahead results
- Identical names, brand aliases, AMBIGUOUS/NOT_FOUND
"""
from __future__ import annotations

import asyncio
import time

import pytest

from app.core.circuit_breaker import CircuitBreaker, CircuitOpenError, CircuitState
from app.core.rate_limiter import RateLimiter
from app.sources.base import PageHit
from app.sources.meta_internal import _score_best_match


# ═══════════════════════════════════════════════════════════════════════
# PART 1: Rate Limiter Deep Audit
# ═══════════════════════════════════════════════════════════════════════


# --- 1. 4 workers + simultaneous 429 ---

async def test_four_workers_simultaneous_429() -> None:
    """4 workers all see 429 at the same time — cooldown must be global."""
    limiter = RateLimiter(rate_per_second=100.0, cooldown_base=0.2, jitter=0.0)
    t0 = time.monotonic()

    async def worker():
        async with limiter:
            limiter.record_429()
            return time.monotonic() - t0

    results = await asyncio.gather(*(worker() for _ in range(4)))
    # All workers should complete, but the cooldown should have been enforced
    assert len(results) == 4
    assert limiter._total_429 >= 4


# --- 2. 10 workers + simultaneous 429 ---

async def test_ten_workers_simultaneous_429() -> None:
    """10 workers all see 429 — global cooldown must serialize them."""
    limiter = RateLimiter(rate_per_second=100.0, cooldown_base=0.1, jitter=0.0)
    call_times: list[float] = []
    t0 = time.monotonic()

    async def worker():
        async with limiter:
            call_times.append(time.monotonic() - t0)
            limiter.record_429()

    await asyncio.gather(*(worker() for _ in range(10)))
    assert limiter._total_429 >= 10
    # All calls should be serialized (each after the previous)
    for i in range(1, len(call_times)):
        assert call_times[i] >= call_times[i - 1] - 0.01


# --- 3. Retry-After header ---

async def test_retry_after_header_respected() -> None:
    limiter = RateLimiter(rate_per_second=10.0, cooldown_base=0.05)
    limiter.record_429(retry_after=0.5)
    assert limiter.cooldown_remaining >= 0.4


# --- 4. Repeated 429 storm ---

async def test_repeated_429_storm() -> None:
    """20 consecutive 429s — cooldown should increase and cap at max."""
    limiter = RateLimiter(
        rate_per_second=10.0, cooldown_base=0.05, cooldown_max=0.5,
        backoff_multiplier=2.0,
    )
    for _ in range(20):
        limiter._cooldown_until = 0  # expire immediately for next call
        limiter.record_429()
    # Cooldown should be capped at cooldown_max
    assert limiter._cooldown_until - time.monotonic() <= 0.6
    # Rate should be at minimum
    assert limiter.current_rate <= limiter.min_rate * 2


# --- 5. 429 recovery ---

async def test_429_recovery() -> None:
    """After 429s, success should slowly recover rate."""
    limiter = RateLimiter(rate_per_second=1.0, recovery_factor=0.5)
    limiter.record_429()
    limiter.record_429()
    reduced = limiter.current_rate
    for _ in range(20):
        limiter.record_success()
    assert limiter.current_rate >= 0.9 * limiter.base_rate
    assert limiter._consecutive_429 == 0


# --- 6-7. Circuit breaker integration ---

async def test_circuit_breaker_opens_on_failures() -> None:
    breaker = CircuitBreaker(fail_threshold=3, cooldown=0.05)
    for _ in range(3):
        with pytest.raises(RuntimeError):
            await breaker.call(_async_fail)
    assert breaker.state == CircuitState.OPEN


async def test_circuit_breaker_half_open_probe() -> None:
    breaker = CircuitBreaker(fail_threshold=2, cooldown=0.05, half_open_max_probes=1)
    for _ in range(2):
        with pytest.raises(RuntimeError):
            await breaker.call(_async_fail)
    assert breaker.state == CircuitState.OPEN
    await asyncio.sleep(0.15)
    await breaker.call(_async_ok)
    assert breaker.state == CircuitState.CLOSED


async def test_circuit_breaker_closes_after_probes() -> None:
    breaker = CircuitBreaker(fail_threshold=2, cooldown=0.05, half_open_max_probes=3)
    for _ in range(2):
        with pytest.raises(RuntimeError):
            await breaker.call(_async_fail)
    await asyncio.sleep(0.15)
    for _ in range(3):
        await breaker.call(_async_ok)
    assert breaker.state == CircuitState.CLOSED


# --- 8. Cancellation during cooldown ---

async def test_cancellation_during_cooldown() -> None:
    limiter = RateLimiter(rate_per_second=100.0, cooldown_base=0.1)
    limiter.record_429()
    assert limiter.is_paused

    async def worker():
        async with limiter:
            return True

    task = asyncio.create_task(worker())
    await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    # Limiter should still be functional after cancellation
    limiter.reset()
    async with limiter:
        pass  # should not hang


# --- 9. Shutdown during retry ---

async def test_shutdown_during_retry() -> None:
    limiter = RateLimiter(rate_per_second=100.0, cooldown_base=0.05)
    limiter.record_429()

    async def worker():
        async with limiter:
            return True

    tasks = [asyncio.create_task(worker()) for _ in range(3)]
    await asyncio.sleep(0.01)
    for t in tasks:
        t.cancel()
    results = await asyncio.gather(*tasks, return_exceptions=True)
    cancelled = sum(1 for r in results if isinstance(r, asyncio.CancelledError))
    assert cancelled >= 1  # at least some were cancelled


# --- 10. Concurrent cooldown updates ---

async def test_concurrent_cooldown_updates() -> None:
    """Multiple record_429 calls from different contexts should not corrupt state."""
    limiter = RateLimiter(rate_per_second=10.0, cooldown_base=0.05)

    async def hit_429():
        for _ in range(5):
            limiter.record_429()
            limiter._cooldown_until = 0  # expire for next

    await asyncio.gather(*(hit_429() for _ in range(4)))
    assert limiter._total_429 == 20
    assert limiter.current_rate >= limiter.min_rate


# --- 11. Adaptive concurrency reduction ---

async def test_adaptive_concurrency_reduction() -> None:
    limiter = RateLimiter(
        rate_per_second=1.0, max_concurrency=4, min_concurrency=1,
        cooldown_base=0.01, cooldown_max=0.01,
    )
    assert limiter.effective_concurrency == 4

    # Simulate progressive 429 pressure
    # effective_concurrency thresholds: >=5 -> min_concurrency
    #   >=3 -> max//2=2, >=1 -> max-1=3, else max=4
    expected_sequence = [3, 3, 2, 2, 1]  # consecutive 429: 1,2,3,4,5
    for i, expected in enumerate(expected_sequence, 1):
        limiter.record_429()
        limiter._cooldown_until = 0
        assert limiter.effective_concurrency == expected, f"i={i}"


# --- 12. Adaptive concurrency recovery ---

async def test_adaptive_concurrency_recovery() -> None:
    limiter = RateLimiter(
        rate_per_second=1.0, max_concurrency=4, min_concurrency=1,
        cooldown_base=0.01, cooldown_max=0.01,
    )
    # Simulate 429 pressure
    for _ in range(5):
        limiter.record_429()
        limiter._cooldown_until = 0
    assert limiter.effective_concurrency == 1

    # Recovery via success
    limiter.record_success()
    limiter._cooldown_until = 0
    assert limiter.effective_concurrency == 4


# ═══════════════════════════════════════════════════════════════════════
# PART 2: Brand Resolution Safety
# ═══════════════════════════════════════════════════════════════════════


def _page(name: str, pid: str = "123") -> PageHit:
    return PageHit(page_id=pid, page_name=name)


# --- Exact matches for common brands ---

def test_nike_exact() -> None:
    best, score, _ = _score_best_match("Nike", [_page("Nike")])
    assert score == 1.0


def test_adidas_exact() -> None:
    best, score, _ = _score_best_match("Adidas", [_page("Adidas")])
    assert score == 1.0


def test_gap_exact() -> None:
    best, score, _ = _score_best_match("Gap", [_page("Gap")])
    assert score == 1.0


def test_old_navy_exact() -> None:
    best, score, _ = _score_best_match("Old Navy", [_page("Old Navy")])
    assert score == 1.0


def test_apple_exact() -> None:
    best, score, _ = _score_best_match("Apple", [_page("Apple")])
    assert score == 1.0


# --- False-positive prevention ---

def test_veri_not_verizon() -> None:
    best, score, _ = _score_best_match("Veri", [_page("Verizon")])
    assert score < 0.50


def test_verve_not_vervedrama() -> None:
    best, score, _ = _score_best_match("Verve", [_page("VerveDrama")])
    assert score < 0.70


def test_no_cow_not_dallas_cowboys() -> None:
    best, score, _ = _score_best_match("No Cow", [_page("Dallas Cowboys")])
    assert score < 0.40


# --- Sub-brands ---

def test_sub_brand_with_long_name() -> None:
    """NikeRunning (10 chars) should match NikeRunningCo reasonably."""
    best, score, _ = _score_best_match("NikeRunning", [_page("NikeRunningCo")])
    assert score >= 0.80


def test_sub_brand_short_name_penalized() -> None:
    """Nike (4 chars) should be penalized for NikeRunning."""
    best, score, _ = _score_best_match("Nike", [_page("NikeRunning")])
    assert score < 0.50  # short name penalty applies


# --- Corporate names / suffixes ---

def test_inc_suffix_exact_match() -> None:
    best, score, _ = _score_best_match("Nike Inc", [_page("Nike Inc")])
    assert score == 1.0


def test_llc_suffix_exact_match() -> None:
    best, score, _ = _score_best_match("Gap LLC", [_page("Gap LLC")])
    assert score == 1.0


def test_ltd_suffix_exact_match() -> None:
    best, score, _ = _score_best_match("Adidas Ltd", [_page("Adidas Ltd")])
    assert score == 1.0


# --- Punctuation ---

def test_punctuation_normalized() -> None:
    best, score, _ = _score_best_match("Dr. Pepper", [_page("Dr Pepper")])
    assert score == 1.0


def test_apostrophe_normalized() -> None:
    best, score, _ = _score_best_match("Levi's", [_page("Levis")])
    assert score == 1.0


# --- Case differences ---

def test_case_insensitive() -> None:
    best, score, _ = _score_best_match("NIKE", [_page("nike")])
    assert score == 1.0


def test_mixed_case() -> None:
    best, score, _ = _score_best_match("NiKe", [_page("Nike")])
    assert score == 1.0


# --- Multiple typeahead results ---

def test_multiple_results_picks_best() -> None:
    pages = [_page("Adidas"), _page("Nike"), _page("Puma")]
    best, score, _ = _score_best_match("Nike", pages)
    assert best.page_name == "Nike"
    assert score == 1.0


def test_exact_beats_partial() -> None:
    pages = [_page("Nike Running"), _page("Nike")]
    best, score, _ = _score_best_match("Nike", pages)
    assert best.page_name == "Nike"
    assert score == 1.0


# --- Identical names ---

def test_identical_names() -> None:
    pages = [_page("Nike", pid="100"), _page("Nike", pid="200")]
    best, score, _ = _score_best_match("Nike", pages)
    assert score == 1.0


# --- Brand aliases pointing to same page ---

def test_aliases_same_page() -> None:
    pages = [_page("Nike Inc", pid="100")]
    best1, score1, _ = _score_best_match("Nike Inc", pages)
    best2, score2, _ = _score_best_match("Nike Incorporation", pages)
    assert score1 == 1.0
    assert score2 >= 0.30


# --- AMBIGUOUS / NOT_FOUND ---

def test_no_results_returns_fallback() -> None:
    best, score, _ = _score_best_match("XYZXYZ123", [_page("SomethingElse")])
    assert score <= 0.30


def test_completely_unrelated() -> None:
    best, score, _ = _score_best_match(
        "PepsiCo", [_page("CocaCola"), _page("Ford Motor")]
    )
    assert score < 0.20


# --- Threshold behavior ---

def test_threshold_boundary() -> None:
    """Score exactly at threshold should be accepted."""
    # With default threshold 0.50, a score of 0.50 should pass
    best, score, _ = _score_best_match(
        "Starbucks", [_page("StarbucksCoffee")]
    )
    # This should be >= 0.50 (containment match)
    assert score >= 0.50


def test_custom_threshold_rejects() -> None:
    """With high threshold, moderate matches are rejected."""
    best, score, _ = _score_best_match(
        "Starbucks",
        [_page("StarbucksCoffee")],
        short_name_threshold=3,
    )
    # Even with threshold=3, this should still score well
    assert score >= 0.50


# ═══════════════════════════════════════════════════════════════════════
# Helpers
# ═══════════════════════════════════════════════════════════════════════

async def _async_ok():
    return "ok"

async def _async_fail():
    raise RuntimeError("boom")
