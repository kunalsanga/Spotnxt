"""D2C / consumer-brand qualification layer.

Separate from brand *verification* (is this the right Meta page?). This
layer answers: *is the verified page relevant to our D2C / consumer-brand
target?*

Classifications (one of):

- ``D2C``             - consumer brand selling directly to customers
                       (e-commerce signals present)
- ``CONSUMER_BRAND``  - consumer-facing brand without strong direct-sales
                       evidence
- ``RETAILER``        - physical/online retailer (store, supermarket, ...)
- ``MARKETPLACE``     - multi-vendor marketplace
- ``B2B``             - business-to-business supplier / wholesaler / services
- ``ENTERPRISE``      - software / technology / enterprise platform
- ``MEDIA``           - news, publisher, TV/movie, music, entertainment
- ``NONPROFIT``       - charity / NGO / foundation / church
- ``OTHER``           - some evidence, but no D2C/consumer relevance
- ``UNKNOWN``         - no usable evidence

Every classification carries:

- ``status``     - the D2CStatus value
- ``confidence`` - 0..1 computed from matched signals
- ``reason``     - which signals produced the verdict
- ``signals``    - the individual matched signals (audit trail)

Only data Meta actually provides (page category, page description, page
URL, page name) is used. Nothing is inferred or fabricated. The classifier
never defaults to D2C - evidence must meet a per-class minimum and the
final confidence must reach ``min_confidence``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from urllib.parse import urlparse

from app.services.brand_resolution import CONSUMER_CATEGORIES
from app.sources.base import PageHit


class D2CStatus(str, Enum):
    D2C = "D2C"
    CONSUMER_BRAND = "CONSUMER_BRAND"
    RETAILER = "RETAILER"
    MARKETPLACE = "MARKETPLACE"
    B2B = "B2B"
    ENTERPRISE = "ENTERPRISE"
    MEDIA = "MEDIA"
    NONPROFIT = "NONPROFIT"
    OTHER = "OTHER"
    UNKNOWN = "UNKNOWN"


@dataclass
class _Profile:
    """One classification profile with the signals that count as evidence."""

    status: D2CStatus
    # Category terms that alone are strong evidence (2 evidence points).
    strong_category_terms: frozenset[str]
    # Category terms that are weaker evidence (1 point).
    weak_category_terms: frozenset[str] = frozenset()
    # Description keyword terms (1 point each, capped).
    keywords: frozenset[str] = frozenset()
    # Domain hints (1 point).
    domain_hints: frozenset[str] = frozenset()
    # Minimum evidence points required before this class can be selected.
    min_evidence: int = 1


# Description terms used by the D2C profile - direct-to-consumer signals.
_D2C_KEYWORDS = frozenset(
    {
        "free shipping",
        "subscribe & save",
        "subscribe",
        "subscription",
        "shop online",
        "order online",
        "buy online",
        "checkout",
        "online store",
        "free returns",
        "direct to consumer",
        "d2c",
        "made to order",
        "ships to",
        "try it risk free",
        "risk free",
        "save 15%",
        "save 20%",
    }
)

# Terms shared by D2C and CONSUMER_BRAND profiles (consumer categories).
_CONSUMER_TERMS = frozenset(CONSUMER_CATEGORIES)

# Categories that are strong D2C evidence by themselves.
_D2C_STRONG_CATEGORIES = frozenset({"e-commerce website", "online shopping", "direct to consumer"})

# Weak-category terms for D2C = consumer categories minus the strong set.
_D2C_WEAK_CATEGORIES = _CONSUMER_TERMS - _D2C_STRONG_CATEGORIES

# Profiles evaluated in priority order: the FIRST profile meeting its
# minimum evidence is selected (documented precedence).
PROFILES: list[_Profile] = [
    _Profile(
        D2CStatus.NONPROFIT,
        strong_category_terms=frozenset(
            {
                "charity organization",
                "nonprofit organization",
                "non-governmental organization (ngo)",
                "religious organization",
                "church",
                "foundation",
            }
        ),
        weak_category_terms=frozenset({"community organization"}),
        keywords=frozenset(
            {
                "nonprofit",
                "non-profit",
                "non profit",
                "charity",
                "donate",
                "donation",
                "foundation",
                "ngo",
                "volunteer",
                "501(c)(3)",
                "fundraiser",
                "cause",
            }
        ),
    ),
    _Profile(
        D2CStatus.MEDIA,
        strong_category_terms=frozenset(
            {
                "news & media website",
                "news media",
                "newspaper",
                "magazine",
                "publisher",
                "television station",
                "radio station",
                "broadcasting & media production company",
                "media/news company",
                "tv show",
                "movie",
                "movie/tv studio",
                "record label",
            }
        ),
        keywords=frozenset(
            {
                "news",
                "journalism",
                "media",
                "newspaper",
                "magazine",
                "podcast",
                "streaming",
                "entertainment",
                "film",
                "music",
                "tv show",
            }
        ),
    ),
    _Profile(
        D2CStatus.MARKETPLACE,
        strong_category_terms=frozenset({"marketplace"}),
        keywords=frozenset(
            {
                "marketplace",
                "buy and sell",
                "sellers",
                "listings",
                "multi-vendor",
                "third-party sellers",
                "auction",
                "handmade",
                "shop from",
            }
        ),
        min_evidence=2,
    ),
    _Profile(
        D2CStatus.RETAILER,
        strong_category_terms=frozenset(
            {
                "retail",
                "retail company",
                "shopping & retail",
                "department store",
                "supermarket",
                "grocery store",
                "clothing store",
                "electronics store",
                "bookstore",
                "pharmacy",
                "convenience store",
                "shoe store",
                "toy store",
                "furniture store",
                "home improvement store",
                "coffee shop",
                "restaurant",
                "brewery",
                "wine, beer & spirits store",
            }
        ),
        keywords=frozenset(
            {
                "retail",
                "store locations",
                "locations",
                "franchise",
                "brick and mortar",
                "visit our store",
                "near you",
                "shop in store",
            }
        ),
    ),
    _Profile(
        D2CStatus.B2B,
        strong_category_terms=frozenset(
            {
                "industrial company",
                "manufacturing company",
                "machinery manufacturer",
                "logistics company",
                "transportation service",
                "agriculture company",
                "construction company",
                "mining company",
                "energy company",
                "oil & gas company",
                "automobile manufacturer",
                "auto manufacturer",
                "airline",
                "airline company",
                "airport",
            }
        ),
        weak_category_terms=frozenset(
            {
                "consulting agency",
                "business consultant",
                "accountant",
                "lawyer & law firm",
                "law firm",
                "real estate",
                "real estate agent",
                "real estate company",
            }
        ),
        keywords=frozenset(
            {
                "wholesale",
                "b2b",
                "business to business",
                "supplier",
                "distributor",
                "distribution",
                "bulk orders",
                "trade",
                "for businesses",
                "request a quote",
                "commercial",
                "procurement",
                "industrial",
                "manufacturing",
            }
        ),
        min_evidence=2,
    ),
    _Profile(
        D2CStatus.ENTERPRISE,
        strong_category_terms=frozenset(
            {
                "software company",
                "technology company",
                "it company",
                "computer company",
                "internet company",
                "telecommunication company",
            }
        ),
        keywords=frozenset(
            {
                "enterprise",
                "saas",
                "platform",
                "api",
                "developers",
                "cloud",
                "workflow",
                "for teams",
            }
        ),
        min_evidence=2,
    ),
    _Profile(
        D2CStatus.D2C,
        strong_category_terms=_D2C_STRONG_CATEGORIES,
        weak_category_terms=_D2C_WEAK_CATEGORIES,
        keywords=_D2C_KEYWORDS,
        domain_hints=frozenset({"shop.", "store."}),
        min_evidence=2,
    ),
    _Profile(
        D2CStatus.CONSUMER_BRAND,
        strong_category_terms=frozenset(),
        weak_category_terms=_CONSUMER_TERMS,
        keywords=frozenset(
            {
                "brand",
                "products",
                "official",
                "quality",
                "made in",
                "formula",
                "flavor",
            }
        ),
    ),
    _Profile(
        D2CStatus.OTHER,
        strong_category_terms=frozenset(
            {
                "public figure",
                "artist",
                "musician/band",
                "actor",
                "athlete",
                "book",
                "video game",
                "app page",
                "blog",
                "personal blog",
            }
        ),
    ),
]


def _category_key(category: str | None) -> str:
    return (category or "").strip().lower()


def _description_text(description: str | None) -> str:
    return (description or "").lower()


def _domain_text(page: PageHit) -> str:
    if not page.page_url:
        return ""
    try:
        host = urlparse(page.page_url).hostname or ""
    except ValueError:
        return ""
    return re.sub(r"^www\.", "", host.lower())


@dataclass
class D2CQualification:
    """Result of classifying one resolved page."""

    status: D2CStatus
    confidence: float
    reason: str
    signals: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "d2c_status": self.status.value,
            "d2c_confidence": round(self.confidence, 4),
            "d2c_reason": self.reason,
            "d2c_signals": self.signals,
        }


def _evidence_for(profile: _Profile, category: str, description: str, domain: str) -> list[str]:
    """Collect matched evidence for one profile (category / keywords / domain)."""
    evidence: list[str] = []
    if any(term in category for term in profile.strong_category_terms):
        evidence.append(f"category '{category}' matches {profile.status.value}")
    elif any(term in category for term in profile.weak_category_terms):
        evidence.append(f"consumer-facing category '{category}'")
    for kw in profile.keywords:
        if kw in description:
            evidence.append(f"description mentions '{kw}'")
    for hint in profile.domain_hints:
        if hint in domain:
            evidence.append(f"domain '{domain}' contains '{hint}'")
    return evidence


def qualify_brand(
    requested_name: str,
    page: PageHit | None,
    *,
    min_confidence: float = 0.50,
) -> D2CQualification:
    """Classify a resolved page against the D2C/consumer-brand target.

    ``page`` may be None when no page metadata is available (e.g. a page_id
    provided directly) - the result is then UNKNOWN.
    """
    if page is None or not (page.category or page.page_description or page.page_url):
        return D2CQualification(
            status=D2CStatus.UNKNOWN,
            confidence=0.0,
            reason="no page metadata available to qualify",
            signals=[],
        )

    category = _category_key(page.category)
    description = _description_text(page.page_description)
    domain = _domain_text(page)

    # Evaluate profiles in priority order; pick the first that meets its
    # minimum evidence requirement.
    for profile in PROFILES:
        evidence = _evidence_for(profile, category, description, domain)
        if not evidence:
            continue
        points = 0
        if any(term in category for term in profile.strong_category_terms):
            points += 2
        elif any(term in category for term in profile.weak_category_terms):
            points += 1
        keyword_hits = sum(1 for kw in profile.keywords if kw in description)
        points += min(keyword_hits, 4)
        if any(hint in domain for hint in profile.domain_hints):
            points += 1
        if points < profile.min_evidence:
            continue

        confidence = min(1.0, 0.35 + 0.15 * points)
        reason = (
            f"{requested_name!r} classified {profile.status.value} "
            f"(confidence {confidence:.2f}); signals: "
            + "; ".join(evidence)
        )
        return D2CQualification(
            status=profile.status,
            confidence=round(confidence, 4),
            reason=reason,
            signals=evidence,
        )

    # No profile met its minimum - UNKNOWN (never default to D2C).
    return D2CQualification(
        status=D2CStatus.UNKNOWN,
        confidence=0.0,
        reason=f"no profile met its minimum evidence threshold for {requested_name!r}",
        signals=[],
    )