"""Brand resolution scoring tests — covers the critical false-positive scenarios.

Test cases:
1.  Exact match → 1.0
2.  Strong containment (Nike → NikeRunning) → accepted
3.  Short ambiguous name (< 5 chars) → rejected unless exact
4.  Partial input (Veri → Verizon) → rejected
5.  Unrelated match (No Cow → Dallas Cowboys) → rejected
6.  Token overlap only → capped low
7.  No result → fallback
8.  Duplicate aliases
"""
from __future__ import annotations

import pytest

from app.sources.base import PageHit
from app.sources.meta_internal import _score_best_match


# ── Helpers ───────────────────────────────────────────────────────────

def _page(name: str, pid: str = "123") -> PageHit:
    return PageHit(page_id=pid, page_name=name)


# ── 1. Exact match ────────────────────────────────────────────────────

def test_exact_match() -> None:
    best, score, reason = _score_best_match("Nike", [_page("Nike")])
    assert score == 1.0
    assert "exact" in reason


def test_exact_match_with_punctuation() -> None:
    best, score, reason = _score_best_match("Dr. Pepper", [_page("Dr Pepper")])
    assert score == 1.0


def test_exact_match_case_insensitive() -> None:
    best, score, reason = _score_best_match("NIKE", [_page("nike")])
    assert score == 1.0


# ── 2. Strong containment (long enough names) ─────────────────────────

def test_request_is_prefix_of_page_long_name() -> None:
    """'NikeRunning' (10 chars) is prefix match with 'NikeRunningCo' → good."""
    best, score, reason = _score_best_match(
        "NikeRunning", [_page("NikeRunningCo")]
    )
    assert score >= 0.80


def test_request_strongly_contained_in_page() -> None:
    """'Starbucks' (9 chars) contained in 'StarbucksCoffee' → good."""
    best, score, reason = _score_best_match(
        "Starbucks", [_page("StarbucksCoffee")]
    )
    assert score >= 0.60


# ── 3. Short ambiguous names ──────────────────────────────────────────

def test_short_name_not_exact_rejected() -> None:
    """'Veri' (4 chars) should NOT resolve to 'Verizon'."""
    best, score, reason = _score_best_match(
        "Veri", [_page("Verizon"), _page("Vera Bradley")]
    )
    assert score < 0.50, f"Short name 'Veri' got score {score}, should be rejected"


def test_very_short_name_rejected() -> None:
    """1-2 char names should be rejected unless exact."""
    best, score, reason = _score_best_match("Vi", [_page("Viber")])
    assert score <= 0.10  # effectively zero — below any reasonable threshold


def test_short_name_exact_still_works() -> None:
    """Short name that IS an exact match should score 1.0."""
    best, score, reason = _score_best_match("Gap", [_page("Gap")])
    assert score == 1.0


def test_5_char_name_prefix_moderate() -> None:
    """'Verve' (5 chars) → 'VerveDrama' should score moderate at best."""
    best, score, reason = _score_best_match("Verve", [_page("VerveDrama")])
    # "verve" is prefix of "vervedrama" with extra_len=5 → score ~0.60
    assert score < 0.70, f"'Verve' got score {score} for 'VerveDrama'"


def test_short_prefix_strict() -> None:
    """'Vibe' (4 chars) → 'VibeNation' should be penalized."""
    best, score, reason = _score_best_match("Vibe", [_page("VibeNation")])
    assert score < 0.50


# ── 4. Wrong unrelated match ──────────────────────────────────────────

def test_no_cow_not_dallas_cowboys() -> None:
    """'No Cow' should NOT resolve to 'Dallas Cowboys' (token overlap only)."""
    best, score, reason = _score_best_match(
        "No Cow", [_page("Dallas Cowboys"), _page("No Cow Brand")]
    )
    # Should either pick "No Cow Brand" (exact-ish) or score Dallas low
    if best.page_name == "Dallas Cowboys":
        assert score < 0.40, f"'No Cow' matched 'Dallas Cowboys' with score {score}"
    else:
        assert best.page_name == "No Cow Brand"


def test_weak_token_overlap_rejected() -> None:
    """Single shared word should not be enough."""
    best, score, reason = _score_best_match(
        "Apple Juice Co", [_page("Apple Inc"), _page("Juice Bar")]
    )
    # Apple Juice Co vs Apple Inc: token overlap (apple) + prefix
    # Should be moderate at best
    assert score < 0.70


def test_completely_unrelated() -> None:
    """Completely unrelated names should score very low."""
    best, score, reason = _score_best_match(
        "PepsiCo", [_page("CocaCola"), _page("Ford Motor")]
    )
    assert score < 0.20


# ── 5. Multiple candidates ────────────────────────────────────────────

def test_best_candidate_selected() -> None:
    pages = [_page("Nike Sports"), _page("Nike Running"), _page("Adidas")]
    best, score, reason = _score_best_match("Nike Running", pages)
    # "Nike Running" exact match with "Nike Running"
    assert best.page_name == "Nike Running"
    assert score == 1.0


def test_exact_beats_containment() -> None:
    pages = [_page("Nike Sports"), _page("Nike")]
    best, score, reason = _score_best_match("Nike", pages)
    assert best.page_name == "Nike"
    assert score == 1.0


# ── 6. No result ──────────────────────────────────────────────────────

def test_empty_pages_returns_fallback() -> None:
    """When no pages match, returns first page with minimal score."""
    best, score, reason = _score_best_match("XYZXYZ", [_page("SomethingElse")])
    assert score <= 0.30


# ── 7. Duplicate aliases ─────────────────────────────────────────────

def test_same_page_different_names() -> None:
    """Two different brand names resolving to the same page should both work."""
    pages = [_page("Nike Inc", pid="100")]
    best1, score1, _ = _score_best_match("Nike Inc", pages)
    best2, score2, _ = _score_best_match("Nike Incorporation", pages)
    assert score1 == 1.0  # exact
    # "Nike Incorporation" contains "Nike Inc" — token overlap + containment
    assert score2 >= 0.30  # at least moderate


# ── 8. Configurable threshold ─────────────────────────────────────────

def test_custom_short_name_threshold() -> None:
    """When short_name_threshold=3, a 4-char name should use containment scoring."""
    best, score, reason = _score_best_match(
        "Veri",
        [_page("Verizon")],
        short_name_threshold=3,
    )
    # With threshold=3, "Veri" (4 chars) is above threshold
    # "veri" is prefix of "verizon" with extra_len=3 → 0.85
    assert score >= 0.50


def test_default_threshold_rejects_short() -> None:
    """Default threshold=5 should reject 'Veri' (4 chars)."""
    best, score, reason = _score_best_match(
        "Veri",
        [_page("Verizon")],
        short_name_threshold=5,
    )
    assert score < 0.40
