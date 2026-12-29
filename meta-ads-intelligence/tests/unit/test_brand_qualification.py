"""D2C / consumer-brand qualification tests (TASK 2 / TASK 15).

Covers: D2C brand, consumer brand, B2B, retailer, marketplace, unknown,
plus the guarantee that the classifier never defaults to D2C and every
verdict carries a transparent reason.
"""
from __future__ import annotations

from app.services.brand_qualification import D2CStatus, qualify_brand
from app.sources.base import PageHit


def _page(
    name: str,
    category: str | None = None,
    description: str | None = None,
    url: str | None = None,
) -> PageHit:
    return PageHit(
        page_id="1",
        page_name=name,
        page_url=url,
        page_alias=None,
        page_like_count=None,
        category=category,
        page_description=description,
    )


# ── D2C ───────────────────────────────────────────────────────────────


def test_d2c_brand_with_ecommerce_signals() -> None:
    q = qualify_brand(
        "Olipop",
        _page(
            "Olipop",
            category="Food & Beverage Company",
            description="Shop online. Subscribe & save. Free shipping over $49.",
        ),
    )
    assert q.status == D2CStatus.D2C
    assert q.confidence >= 0.50
    assert "free shipping" in q.reason or "subscribe" in q.reason


def test_d2c_from_ecommerce_category_alone() -> None:
    q = qualify_brand("SomeBrand", _page("SomeBrand", category="E-commerce Website"))
    assert q.status == D2CStatus.D2C
    assert q.confidence >= 0.50


def test_d2c_shop_domain_hint() -> None:
    q = qualify_brand(
        "TeaCo",
        _page(
            "TeaCo",
            category="Food & Beverage Company",
            url="https://www.shop.teaco.com",
        ),
    )
    assert q.status == D2CStatus.D2C
    assert "shop." in q.reason


# ── CONSUMER_BRAND ────────────────────────────────────────────────────


def test_consumer_brand_without_ecommerce_evidence() -> None:
    """A consumer-category page WITHOUT direct-sales signals must NOT be D2C."""
    q = qualify_brand("Nike", _page("Nike", category="Clothing (Brand)"))
    assert q.status == D2CStatus.CONSUMER_BRAND
    assert q.confidence >= 0.50
    assert q.confidence < 1.0


# ── B2B / ENTERPRISE ──────────────────────────────────────────────────


def test_b2b_wholesaler() -> None:
    q = qualify_brand(
        "McMaster-Carr",
        _page(
            "McMaster-Carr",
            category="Industrial Company",
            description="Wholesale industrial supplies. Request a quote for bulk orders.",
        ),
    )
    assert q.status == D2CStatus.B2B


def test_enterprise_software() -> None:
    q = qualify_brand(
        "Salesforce",
        _page(
            "Salesforce",
            category="Software Company",
            description="Enterprise SaaS platform with API for developers.",
        ),
    )
    assert q.status == D2CStatus.ENTERPRISE


def test_b2b_beats_weak_d2c_evidence() -> None:
    """A wholesaler that also sells online must stay B2B, not D2C."""
    q = qualify_brand(
        "SteelCo",
        _page(
            "SteelCo",
            category="Manufacturing Company",
            description="Wholesale steel distribution. Order online for businesses.",
        ),
    )
    assert q.status == D2CStatus.B2B


# ── RETAILER / MARKETPLACE ────────────────────────────────────────────


def test_retailer() -> None:
    q = qualify_brand(
        "Walmart", _page("Walmart", category="Retail Company", description="Store locations nationwide.")
    )
    assert q.status == D2CStatus.RETAILER
    assert "retail" in q.reason


def test_marketplace() -> None:
    q = qualify_brand(
        "Etsy",
        _page(
            "Etsy",
            category="Marketplace",
            description="Buy and sell handmade goods from third-party sellers.",
        ),
    )
    assert q.status == D2CStatus.MARKETPLACE


# ── MEDIA / NONPROFIT / OTHER ─────────────────────────────────────────


def test_media() -> None:
    q = qualify_brand(
        "CNN", _page("CNN", category="News Media", description="Breaking news and journalism.")
    )
    assert q.status == D2CStatus.MEDIA


def test_nonprofit() -> None:
    q = qualify_brand(
        "Red Cross",
        _page("Red Cross", category="Nonprofit Organization", description="Donate now. Volunteer."),
    )
    assert q.status == D2CStatus.NONPROFIT


def test_public_figure_is_other_not_d2c() -> None:
    q = qualify_brand("Dwayne Johnson", _page("Dwayne Johnson", category="Public Figure"))
    assert q.status == D2CStatus.OTHER


# ── UNKNOWN / no metadata ─────────────────────────────────────────────


def test_no_metadata_is_unknown() -> None:
    q = qualify_brand("MysteryBrand", _page("MysteryBrand"))
    assert q.status == D2CStatus.UNKNOWN
    assert q.confidence == 0.0


def test_none_page_is_unknown() -> None:
    q = qualify_brand("MysteryBrand", None)
    assert q.status == D2CStatus.UNKNOWN
    assert "no page metadata" in q.reason


def test_never_defaults_to_d2c() -> None:
    """Weak/absent evidence must never produce D2C."""
    q = qualify_brand(
        "GenericCo", _page("GenericCo", category="Internet Company", description="About us page.")
    )
    assert q.status != D2CStatus.D2C


# ── Transparency ──────────────────────────────────────────────────────


def test_reason_lists_signals() -> None:
    q = qualify_brand(
        "Nike", _page("Nike", category="Clothing (Brand)", description="Official products.")
    )
    assert q.status == D2CStatus.CONSUMER_BRAND
    assert q.signals, "classification must carry an audit trail"
    assert "clothing (brand)" in q.reason.lower() or "official" in q.reason


def test_as_dict_shape() -> None:
    q = qualify_brand("Olipop", _page("Olipop", category="E-commerce Website"))
    d = q.as_dict()
    assert d["d2c_status"] == "D2C"
    assert "d2c_confidence" in d and "d2c_reason" in d and "d2c_signals" in d