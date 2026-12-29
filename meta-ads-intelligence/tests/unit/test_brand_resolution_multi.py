"""Multi-signal brand resolution tests.

Covers the TASK 1 / TASK 15 scenarios: exact match, case differences,
aliases, ambiguous brands (Columbia), wrong candidates, low confidence,
unrelated company, punctuation, descriptive prefix ("Drink Olipop").
"""
from __future__ import annotations

import pytest

from app.services.brand_resolution import (
    VerificationStatus,
    core_name,
    normalize_name,
    score_candidates,
    verify_brand,
)
from app.sources.base import PageHit


def _page(
    name: str,
    pid: str = "123",
    category: str | None = None,
    alias: str | None = None,
    url: str | None = None,
    likes: int | None = None,
) -> PageHit:
    return PageHit(
        page_id=pid,
        page_name=name,
        page_url=url,
        page_alias=alias,
        page_like_count=likes,
        category=category,
    )


# ── Exact / case / punctuation ────────────────────────────────────────


def test_exact_match_confirmed() -> None:
    v = verify_brand("Nike", [_page("Nike")])
    assert v.status == VerificationStatus.CONFIRMED
    assert v.confidence == 1.0
    assert v.selected_page.page_name == "Nike"


def test_case_differences_confirmed() -> None:
    v = verify_brand("NIKE", [_page("nike"), _page("Adidas")])
    assert v.status == VerificationStatus.CONFIRMED
    assert v.selected_page.page_name == "nike"


def test_punctuation_normalized() -> None:
    v = verify_brand("Dr. Pepper", [_page("Dr Pepper")])
    assert v.status == VerificationStatus.CONFIRMED


def test_exact_beats_containment() -> None:
    v = verify_brand("Nike", [_page("Nike Sports"), _page("Nike")])
    assert v.selected_page.page_name == "Nike"
    assert v.status == VerificationStatus.CONFIRMED


# ── Aliases ───────────────────────────────────────────────────────────


def test_alias_match() -> None:
    v = verify_brand("Olipop", [_page("Olipop Soda", alias="olipop")])
    assert v.status == VerificationStatus.CONFIRMED
    assert v.confidence >= 0.90


# ── Descriptive prefix ("Drink Olipop") ───────────────────────────────


def test_descriptive_prefix_recognizes_core_brand() -> None:
    """'Drink Olipop' must surface 'Olipop' as the best candidate while
    remaining in REVIEW (verified, not blindly accepted)."""
    v = verify_brand(
        "Drink Olipop",
        [
            _page("Olipop"),
            _page("Olipop Recipes"),
        ],
    )
    assert v.selected_page.page_name == "Olipop"
    assert v.status == VerificationStatus.REVIEW
    assert "core name" in v.reason or any(
        "core name" in s for s in v.alternatives[0].signals
    )


def test_core_name_extraction() -> None:
    assert core_name("Drink Olipop") == "Olipop"
    assert core_name("Shop Nike") == "Nike"
    assert core_name("The Gap") == "Gap"
    assert core_name("Nike") == "Nike"  # no prefix -> unchanged


# ── Ambiguous multi-entity names (Columbia) ───────────────────────────


def test_columbia_prefers_consumer_entity_and_reviews() -> None:
    """'Columbia' must NOT silently pick Columbia University / Gas."""
    v = verify_brand(
        "Columbia",
        [
            _page("Columbia University", pid="1", category="University"),
            _page("Columbia Sportswear", pid="2", category="Sporting Goods Store"),
            _page("Columbia Gas", pid="3", category="Utilities"),
        ],
    )
    assert v.selected_page.page_name == "Columbia Sportswear"
    assert v.status == VerificationStatus.REVIEW  # verified, not confirmed
    assert "Columbia Sportswear" in v.reason
    # The sportswear page must rank above university / gas.
    names = [alt.page.page_name for alt in v.alternatives]
    assert names[0] == "Columbia Sportswear"
    assert "Columbia University" in names


def test_columbia_no_category_stays_review() -> None:
    """Without category evidence an ambiguous multi-match must not confirm."""
    v = verify_brand(
        "Columbia",
        [_page("Columbia Sportswear", pid="1"), _page("Columbia University", pid="2")],
    )
    assert v.status != VerificationStatus.CONFIRMED


# ── Wrong / low-confidence candidates ─────────────────────────────────


def test_short_name_wrong_candidate_rejected() -> None:
    """'Veri' must never become 'Verizon'."""
    v = verify_brand("Veri", [_page("Verizon"), _page("Vera Bradley")])
    assert v.status == VerificationStatus.REJECTED


def test_unrelated_company_rejected() -> None:
    v = verify_brand("PepsiCo", [_page("Coca-Cola"), _page("Ford Motor")])
    assert v.status == VerificationStatus.REJECTED


def test_no_cow_not_dallas_cowboys() -> None:
    """Single token overlap must not produce a match."""
    v = verify_brand(
        "No Cow",
        [_page("Dallas Cowboys"), _page("No Cow Brand")],
    )
    assert v.selected_page.page_name == "No Cow Brand"
    assert v.status == VerificationStatus.REVIEW
    cowboys = [a for a in v.alternatives if a.page.page_name == "Dallas Cowboys"]
    if cowboys:
        assert cowboys[0].score < 0.40


def test_unrelated_single_candidate_rejected() -> None:
    v = verify_brand("NikeRunningClub", [_page("Old Navy")])
    assert v.status == VerificationStatus.REJECTED


def test_low_confidence_prefix_match_is_review_not_confirmed() -> None:
    """A short page name as a prefix of a long request is at best REVIEW."""
    v = verify_brand("NikeRunningClub", [_page("Nike")])
    assert v.status == VerificationStatus.REVIEW
    assert v.confidence < 0.80


# ── Ranking / alternatives ────────────────────────────────────────────


def test_alternatives_are_ranked_and_scored() -> None:
    v = verify_brand(
        "Nike",
        [_page("Nike Running"), _page("Nike"), _page("Adidas")],
    )
    assert v.selected_page.page_name == "Nike"
    assert len(v.alternatives) >= 2
    scores = [a.score for a in v.alternatives]
    assert scores == sorted(scores, reverse=True)


def test_verify_requires_candidates() -> None:
    with pytest.raises(ValueError):
        verify_brand("Nike", [])


def test_thresholds_are_configurable() -> None:
    # "Starbucks" vs "StarbucksCoffee" scores 0.65 (containment) - the
    # status flips depending on the configured confirm threshold.
    v = verify_brand(
        "Starbucks",
        [_page("StarbucksCoffee")],
        confirm_threshold=0.60,
        review_threshold=0.40,
    )
    assert v.status == VerificationStatus.CONFIRMED
    v2 = verify_brand(
        "Starbucks",
        [_page("StarbucksCoffee")],
        confirm_threshold=0.80,
        review_threshold=0.40,
    )
    assert v2.status == VerificationStatus.REVIEW


def test_score_candidates_returns_sorted() -> None:
    scored = score_candidates("Nike", [_page("Adidas"), _page("Nike")])
    assert scored[0].page.page_name == "Nike"
    assert scored[0].score == 1.0


def test_normalize_name_helper() -> None:
    assert normalize_name("Dr. Pepper") == "drpepper"
    assert normalize_name("  Nike  ") == "nike"