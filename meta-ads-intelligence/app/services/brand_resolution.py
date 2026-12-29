"""Multi-signal brand resolution and verification.

Replaces the single-signal name scorer used by the internal source with a
transparent multi-signal ranker. Every requested brand produces:

- a **confidence score** (0..1)
- a **verification status**: CONFIRMED / REVIEW / REJECTED
- a **verification reason** (which signals were used)
- the **selected page**
- **candidate alternatives** (each with its own score + signals)

Signals (only data Meta actually provides via the typeahead endpoint is
used - nothing is inferred or fabricated):

1. Normalized exact name match
2. Page alias match
3. Core-name match after stripping descriptive prefixes ("Drink Olipop" -> "Olipop")
4. Prefix / containment tiers with length heuristics
5. Token overlap (Jaccard on meaningful tokens)
6. Page category (consumer vs non-consumer category sets)
7. Page URL domain tokens
8. Like-count as a tiebreaker between near-equal candidates

Rules that PREVENT false positives:

- Short names must be exact (or a tiny prefix) - "Veri" never becomes "Verizon".
- One/two-character names are rejected unless exact.
- Category evidence can nudge a genuinely ambiguous name but can never
  manufacture a CONFIRMED match by itself.
- When several candidates share the request token ("Columbia" -> Sportswear /
  University / Gas), the best consumer-category candidate is preferred and
  the match lands in REVIEW unless a strong name signal exists.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from urllib.parse import urlparse

from app.sources.base import PageHit

# ---------------------------------------------------------------------------
# Statuses
# ---------------------------------------------------------------------------


class VerificationStatus(str, Enum):
    CONFIRMED = "CONFIRMED"
    REVIEW = "REVIEW"
    REJECTED = "REJECTED"


# ---------------------------------------------------------------------------
# Category lexicons (transparent - extend as needed)
# ---------------------------------------------------------------------------

# Meta page categories that strongly suggest a consumer-facing advertiser.
CONSUMER_CATEGORIES = {
    "clothing",
    "apparel",
    "retail",
    "retail company",
    "shopping & retail",
    "clothing (brand)",
    "food & beverage",
    "food & beverage company",
    "food and drink",
    "health & beauty",
    "cosmetics",
    "personal care",
    "consumer goods",
    "consumer electronics",
    "fashion",
    "jewelry & watches",
    "shoes",
    "sporting goods store",
    "sporting goods",
    "outdoor & sporting goods company",
    "household goods",
    "baby goods",
    "pet supplies",
    "toy store",
    "home decor",
    "furniture",
    "kitchen & dining",
    "nutritionist",
    "vitamins/supplements",
    "supplement",
    "beverage",
    "coffee shop",
    "brewery",
    "wine, beer & spirits store",
    "restaurant",
    "restaurant supply",
    "e-commerce website",
    "online shopping",
    "website",
    "brand",
    "product/service",
}

# Page categories that strongly suggest a NON consumer-advertiser entity.
NON_CONSUMER_CATEGORIES = {
    "university",
    "college & university",
    "school",
    "high school",
    "middle school",
    "elementary school",
    "education",
    "educational consultant",
    "government organization",
    "government official",
    "government building",
    "public & government service",
    "political organization",
    "political party",
    "politician",
    "news & media website",
    "news media",
    "newspaper",
    "media/news company",
    "broadcasting & media production company",
    "television station",
    "radio station",
    "magazine",
    "publisher",
    "bank/financial services",
    "bank",
    "financial service",
    "investment bank",
    "insurance company",
    "insurance broker",
    "real estate agent",
    "real estate company",
    "real estate",
    "lawyer & law firm",
    "law firm",
    "hospital",
    "hospital/clinic",
    "doctor",
    "dentist",
    "accountant",
    "consulting agency",
    "business consultant",
    "it company",
    "computer company",
    "software company",
    "technology company",
    "internet company",
    "telecommunication company",
    "automobile manufacturer",
    "auto manufacturer",
    "airline",
    "airport",
    "airline company",
    "transportation service",
    "logistics company",
    "industrial company",
    "manufacturing company",
    "machinery manufacturer",
    "energy company",
    "oil & gas company",
    "utilities",
    "utility company",
    "construction company",
    "mining company",
    "agriculture company",
    "charity organization",
    "non-governmental organization (ngo)",
    "nonprofit organization",
    "community organization",
    "religious organization",
    "church",
    "public figure",
    "artist",
    "musician/band",
    "actor",
    "athlete",
    "movie",
    "tv show",
    "movie/tv studio",
    "record label",
    "book",
    "video game",
    "app page",
    "website",
    "blog",
    "personal blog",
}

# Words that Meta frequently prefixes to page names of the SAME entity
# ("Drink Olipop" is really "Olipop"; "Shop Nike" -> "Nike").
DESCRIPTIVE_PREFIXES = (
    "drink",
    "shop",
    "store",
    "official",
    "get",
    "buy",
    "order",
    "the",
    "my",
    "best",
    "top",
)

_STOPWORDS = {
    "the",
    "and",
    "or",
    "of",
    "for",
    "co",
    "inc",
    "llc",
    "llp",
    "ltd",
    "corp",
    "corporation",
    "company",
    "group",
    "brand",
    "official",
    "usa",
    "us",
    "uk",
    "online",
    "store",
}


# ---------------------------------------------------------------------------
# Normalization helpers
# ---------------------------------------------------------------------------


def normalize_name(name: str) -> str:
    """Lowercase alphanumeric-only form: 'Dr. Pepper' -> 'drpepper'."""
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def meaningful_tokens(name: str) -> set[str]:
    tokens = set(re.split(r"[^a-z0-9]", (name or "").lower()))
    return {t for t in tokens if t and t not in _STOPWORDS}


def core_name(name: str) -> str:
    """Strip common descriptive prefixes/suffixes to find the core entity.

    'Drink Olipop' -> 'Olipop'; 'Shop Nike' -> 'Nike'. Used ONLY as an
    extra alias signal - a core match still requires verification and can
    never confirm on its own. Original casing is preserved.
    """
    original = (name or "").strip()
    lowered = original.lower()
    for prefix in DESCRIPTIVE_PREFIXES:
        if lowered.startswith(prefix + " ") or lowered == prefix:
            rest = original[len(prefix):].strip()
            if rest:
                return rest
    return original


def _category_key(category: str | None) -> str:
    if not category:
        return ""
    return category.strip().lower()


def _category_is_consumer(category: str | None) -> bool:
    key = _category_key(category)
    return any(term in key for term in CONSUMER_CATEGORIES)


def _category_is_non_consumer(category: str | None) -> bool:
    key = _category_key(category)
    return any(term in key for term in NON_CONSUMER_CATEGORIES)


def _page_domain_tokens(page: PageHit) -> set[str]:
    if not page.page_url:
        return set()
    try:
        host = urlparse(page.page_url).hostname or ""
    except ValueError:
        return set()
    host = re.sub(r"^www\.", "", host.lower())
    return {t for t in host.split(".") if t and t not in _STOPWORDS}


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------


@dataclass
class CandidateScore:
    """One ranked candidate with a breakdown of the signals used."""

    page: PageHit
    score: float
    signals: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "page_id": self.page.page_id,
            "page_name": self.page.page_name,
            "page_url": self.page.page_url,
            "page_category": self.page.category,
            "page_like_count": self.page.page_like_count,
            "score": self.score,
            "signals": self.signals,
        }


def score_candidate(requested_name: str, page: PageHit) -> CandidateScore:
    """Score a single candidate page against the requested brand name."""
    target = normalize_name(requested_name)
    page_norm = normalize_name(page.page_name)
    signals: list[str] = []
    score = 0.0

    # ── 1. Exact normalized match ──────────────────────────────────
    if page_norm and page_norm == target:
        signals.append("exact normalized name match")
        return CandidateScore(page=page, score=1.0, signals=signals)

    # ── 2. Page alias match ────────────────────────────────────────
    alias_norm = normalize_name(page.page_alias)
    if alias_norm and alias_norm == target:
        signals.append("exact alias match")
        return CandidateScore(page=page, score=0.95, signals=signals)

    # ── 3. Core-name match (descriptive prefix stripped) ───────────
    core = normalize_name(core_name(requested_name))
    if core and core != target and core == page_norm:
        signals.append(
            f"core name '{core_name(requested_name)}' after stripping descriptive prefix"
        )
        score = max(score, 0.70)

    # ── 4. Prefix / containment tiers ──────────────────────────────
    if target and page_norm:
        if page_norm.startswith(target):
            extra = len(page_norm) - len(target)
            if extra <= 3:
                score = max(score, 0.85)
                signals.append(f"page name is request + {extra} chars")
            elif extra <= 6:
                score = max(score, 0.60)
                signals.append(f"page name is request + {extra} chars (possible sub-brand)")
            else:
                score = max(score, 0.40)
                signals.append(f"page name starts with request but is much longer (+{extra} chars)")
        elif target.startswith(page_norm) and len(page_norm) >= 4:
            extra = len(target) - len(page_norm)
            if extra <= 5:
                score = max(score, 0.75)
                signals.append(f"page name is prefix of request (+{extra} chars)")
            else:
                score = max(score, 0.50)
                signals.append("page name is prefix of request but request is much longer")
        elif target in page_norm:
            extra = len(page_norm) - len(target)
            if extra <= 5:
                score = max(score, 0.65)
                signals.append(f"request contained in page name (+{extra} chars)")
            else:
                score = max(score, 0.40)
                signals.append(f"request contained in page name but page much longer (+{extra} chars)")

    # ── 5. Token overlap (Jaccard on meaningful tokens) ────────────
    if score < 0.85:
        req_tokens = meaningful_tokens(requested_name)
        page_tokens = meaningful_tokens(page.page_name)
        if req_tokens and page_tokens:
            overlap = req_tokens & page_tokens
            if overlap:
                ratio = len(overlap) / max(len(req_tokens), len(page_tokens))
                if req_tokens <= page_tokens and ratio >= 0.8:
                    score = max(score, 0.55 + 0.1 * ratio)
                    signals.append(f"all request tokens present: {sorted(overlap)}")
                elif ratio >= 0.5:
                    score = max(score, 0.25 + 0.05 * ratio)
                    signals.append(f"partial token overlap: {sorted(overlap)}")
                else:
                    score = max(score, 0.10)
                    signals.append(f"weak token overlap: {sorted(overlap)}")

    # ── 6. Category signal (never manufactures CONFIRMED alone) ────
    if _category_is_consumer(page.category):
        if score >= 0.30:
            score = min(score + 0.10, 0.60)
            signals.append(f"consumer category '{page.category}'")
        else:
            signals.append(f"consumer category '{page.category}' (too weak to boost)")
    elif _category_is_non_consumer(page.category):
        score = max(0.0, score - 0.10)
        signals.append(f"non-consumer category '{page.category}'")

    # ── 7. Page URL domain tokens ──────────────────────────────────
    domain_tokens = _page_domain_tokens(page)
    if domain_tokens and meaningful_tokens(requested_name) & domain_tokens:
        score = min(score + 0.05, 1.0)
        signals.append(f"page URL domain tokens overlap request: {sorted(domain_tokens)}")

    # ── Hard penalties (false-positive guards) ─────────────────────
    if len(target) < 5 and score < 1.0:
        # Short names must be exact or a tiny prefix.
        if page_norm.startswith(target) and len(page_norm) - len(target) <= 2:
            score = min(score, 0.40)
            signals.append("short name prefix match (borderline)")
        else:
            score = min(score, 0.10)
            signals.append("short name penalty (not exact)")
    if len(target) <= 2 and score < 1.0:
        score = 0.0
        signals = ["one/two-char name rejected (not exact)"]
    if score > 0 and page_norm and not page_norm.startswith(target) and not target.startswith(page_norm):
        len_ratio = len(page_norm) / max(len(target), 1)
        if len_ratio > 3.0:
            score *= 0.5
            signals.append(f"page name much longer than request (ratio={len_ratio:.1f})")

    return CandidateScore(page=page, score=round(min(score, 1.0), 4), signals=signals)


def score_candidates(requested_name: str, pages: list[PageHit]) -> list[CandidateScore]:
    """Score every candidate and return them sorted by score (desc)."""
    scored = [score_candidate(requested_name, page) for page in pages]
    # Like-count is a tiebreaker for near-equal scores only.
    scored.sort(
        key=lambda c: (round(c.score, 3), c.page.page_like_count or 0),
        reverse=True,
    )
    return scored


def _status_for(score: float, confirm_threshold: float, review_threshold: float) -> VerificationStatus:
    if score >= confirm_threshold:
        return VerificationStatus.CONFIRMED
    if score >= review_threshold:
        return VerificationStatus.REVIEW
    return VerificationStatus.REJECTED


# ---------------------------------------------------------------------------
# Public verification entry point
# ---------------------------------------------------------------------------


@dataclass
class BrandVerification:
    """Full result of resolving + verifying one requested brand."""

    requested_brand: str
    confidence: float
    status: VerificationStatus
    reason: str
    selected_page: PageHit | None = None
    alternatives: list[CandidateScore] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "requested_brand": self.requested_brand,
            "confidence": self.confidence,
            "status": self.status.value,
            "reason": self.reason,
            "selected_page": {
                "page_id": self.selected_page.page_id if self.selected_page else None,
                "page_name": self.selected_page.page_name if self.selected_page else None,
                "page_url": self.selected_page.page_url if self.selected_page else None,
                "page_category": self.selected_page.category if self.selected_page else None,
            }
            if self.selected_page
            else None,
            "alternatives": [
                {
                    "page_id": alt.page.page_id,
                    "page_name": alt.page.page_name,
                    "page_url": alt.page.page_url,
                    "page_category": alt.page.category,
                    "score": alt.score,
                    "signals": alt.signals,
                }
                for alt in self.alternatives
            ],
        }


def _shared_token_candidates(
    ranked: list[CandidateScore], target: str
) -> list[CandidateScore]:
    """Candidates whose page name extends the request token (e.g. 'Columbia'
    -> 'Columbia Sportswear' / 'Columbia Gas'). These are the genuinely
    ambiguous alternatives for a multi-entity request name."""
    if not target:
        return []
    return [
        c for c in ranked if c.score > 0 and normalize_name(c.page.page_name).startswith(target)
    ]


def verify_brand(
    requested_name: str,
    pages: list[PageHit],
    *,
    confirm_threshold: float = 0.80,
    review_threshold: float = 0.50,
    max_alternatives: int = 5,
) -> BrandVerification:
    """Rank candidates and produce a verified decision for one brand.

    Raises ValueError if no candidates are provided.
    """
    if not pages:
        raise ValueError("verify_brand requires at least one candidate page")

    ranked = score_candidates(requested_name, pages)
    best = ranked[0]
    target = normalize_name(requested_name)

    # ── Ambiguous shared-token preference ───────────────────────────
    # Several candidates extend the same request token in different
    # directions ("Columbia" -> University / Sportswear / Gas). When the
    # top match is weak, prefer the consumer-facing candidate. The bonus is
    # capped below the confirm threshold so category evidence can NEVER
    # manufacture a CONFIRMED match by itself (documented guarantee).
    shared = _shared_token_candidates(ranked, target)
    if len(shared) >= 2 and best.score < confirm_threshold:
        consumer = [c for c in shared if _category_is_consumer(c.page.category)]
        if consumer:
            top_consumer = max(consumer, key=lambda c: c.score)
            if top_consumer is not best:
                # Lift the best consumer candidate above every non-consumer
                # shared-token competitor ("Columbia" -> Gas at 0.75 vs
                # Sportswear at 0.50), but never above the confirm threshold -
                # category evidence alone can never confirm a match.
                highest_non_consumer = max(
                    (c.score for c in shared if not _category_is_consumer(c.page.category)),
                    default=0.0,
                )
                floor = min(highest_non_consumer + 0.05, confirm_threshold - 0.01)
                if top_consumer.score < floor:
                    top_consumer.score = round(floor, 4)
                    top_consumer.signals.append(
                        "ambiguous shared token; preferred consumer-category candidate "
                        f"(category '{top_consumer.page.category}')"
                    )
                    ranked.sort(
                        key=lambda c: (round(c.score, 3), c.page.page_like_count or 0),
                        reverse=True,
                    )
                    best = ranked[0]

    status = _status_for(best.score, confirm_threshold, review_threshold)

    if status == VerificationStatus.CONFIRMED:
        reason = f"confidence {best.score:.2f} >= {confirm_threshold:.2f}; " + "; ".join(best.signals)
    elif status == VerificationStatus.REVIEW:
        reason = (
            f"best candidate '{best.page.page_name}' confidence {best.score:.2f} "
            f"({review_threshold:.2f} <= score < {confirm_threshold:.2f}); "
            "verify before relying. Signals: " + "; ".join(best.signals[:4])
        )
        if len(ranked) > 1:
            reason += (
                f"; {len(ranked) - 1} alternative candidate(s) - "
                + ", ".join(
                    f"{alt.page.page_name} ({alt.score:.2f})" for alt in ranked[1:3]
                )
            )
    else:
        reason = (
            f"confidence {best.score:.2f} below review threshold {review_threshold:.2f}; "
            "no acceptable candidate. Signals: " + "; ".join(best.signals[:4])
        )

    return BrandVerification(
        requested_brand=requested_name,
        confidence=best.score,
        status=status,
        reason=reason,
        selected_page=best.page,
        alternatives=ranked[:max_alternatives],
    )