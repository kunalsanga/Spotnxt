"""Idempotent ad persistence with content fingerprinting.

``meta_ad_id`` is the idempotency anchor: running a brand twice never
duplicates rows. On conflict we check a content fingerprint to avoid
unnecessary UPDATEs when ad content hasn't changed.

Insert vs update is distinguished with the ``RETURNING (xmax = 0)``
trick (PostgreSQL system column): freshly inserted rows have xmax = 0.

Content fingerprinting: a SHA-256 of the normalized ad's mutable fields
is computed. If the fingerprint matches the stored one, only ``last_seen_at``
is updated — skipping expensive column rewrites.
"""
from __future__ import annotations

import hashlib
import json
import logging
from decimal import Decimal

from sqlalchemy import case as sa_case, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Ad
from app.normalization.ads import NormalizedAd

logger = logging.getLogger(__name__)


def _content_fingerprint(ad: NormalizedAd) -> str:
    """Compute a SHA-256 fingerprint of the ad's mutable content fields.

    Used to detect unchanged ads and skip unnecessary UPDATEs.
    Only includes fields that actually change between collections.
    """
    payload = (
        ad.primary_text or "",
        ad.headline or "",
        ad.description or "",
        ad.cta or "",
        ad.landing_url or "",
        ad.status or "",
        tuple(ad.platforms or ()),
        tuple(ad.languages or ()),
        ad.image_urls[0] if ad.image_urls else "",
        ad.video_url or "",
    )
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]


def _ad_values(ad: NormalizedAd, brand_id: int, campaign_id: int | None, data_source: str | None = None) -> dict:
    image_url = ad.image_urls[0] if ad.image_urls else None
    ad_library_url = None
    if ad.meta_ad_id:
        ad_library_url = f"https://www.facebook.com/ads/library/?id={ad.meta_ad_id}"
    return {
        "meta_ad_id": ad.meta_ad_id,
        "brand_id": brand_id,
        "campaign_id": campaign_id,
        "page_id": ad.page_id,
        "page_name": ad.page_name,
        "status": ad.status,
        "started_date": ad.started_date,
        "ended_date": ad.ended_date,
        "primary_text": ad.primary_text,
        "headline": ad.headline,
        "description": ad.description,
        "cta": ad.cta,
        "landing_url": ad.landing_url,
        "landing_domain": ad.landing_domain,
        "image_url": image_url,
        "video_url": ad.video_url,
        "ad_library_url": ad_library_url,
        "platforms": ad.platforms or None,
        "languages": ad.languages or None,
        "country": ad.country,
        "spend_lower": _decimal(ad.spend_lower),
        "spend_upper": _decimal(ad.spend_upper),
        "impressions_lower": ad.impressions_lower,
        "impressions_upper": ad.impressions_upper,
        "currency": ad.currency,
        "raw_json": ad.raw_data,
        "data_source": data_source,
        "content_fingerprint": _content_fingerprint(ad),
    }


def _decimal(value: float | None) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except (ValueError, TypeError):
        return None


async def upsert_ads(
    session: AsyncSession,
    *,
    brand_id: int,
    campaign_id: int | None,
    ads: list[NormalizedAd],
    data_source: str | None = None,
) -> tuple[int, int]:
    """Upsert a batch of normalized ads. Returns (inserted, updated).

    A single statement per batch keeps DB round-trips low; the caller
    is responsible for committing.
    """
    if not ads:
        return 0, 0
    values = [_ad_values(ad, brand_id, campaign_id, data_source=data_source) for ad in ads]
    stmt = pg_insert(Ad).values(values)
    # Fingerprint-based conditional update: only rewrite content columns
    # when the ad content actually changed. This reduces WAL writes,
    # CPU, and transaction time for unchanged ads.
    fp_col = Ad.content_fingerprint
    update_cols = {
        "last_seen_at": stmt.excluded.last_seen_at,
        "data_source": stmt.excluded.data_source,
        "content_fingerprint": stmt.excluded.content_fingerprint,
        # Content columns: only update when fingerprint differs
        "page_id": sa.case(
            (fp_col.is_(None) | (fp_col != stmt.excluded.content_fingerprint), stmt.excluded.page_id),
            else_=fp_col,
        ),
        "page_name": sa.case(
            (fp_col.is_(None) | (fp_col != stmt.excluded.content_fingerprint), stmt.excluded.page_name),
            else_=Ad.page_name,
        ),
        "status": sa.case(
            (fp_col.is_(None) | (fp_col != stmt.excluded.content_fingerprint), stmt.excluded.status),
            else_=Ad.status,
        ),
        "started_date": sa.case(
            (fp_col.is_(None) | (fp_col != stmt.excluded.content_fingerprint), stmt.excluded.started_date),
            else_=Ad.started_date,
        ),
        "ended_date": sa.case(
            (fp_col.is_(None) | (fp_col != stmt.excluded.content_fingerprint), stmt.excluded.ended_date),
            else_=Ad.ended_date,
        ),
        "primary_text": sa.case(
            (fp_col.is_(None) | (fp_col != stmt.excluded.content_fingerprint), stmt.excluded.primary_text),
            else_=Ad.primary_text,
        ),
        "headline": sa.case(
            (fp_col.is_(None) | (fp_col != stmt.excluded.content_fingerprint), stmt.excluded.headline),
            else_=Ad.headline,
        ),
        "description": sa.case(
            (fp_col.is_(None) | (fp_col != stmt.excluded.content_fingerprint), stmt.excluded.description),
            else_=Ad.description,
        ),
        "cta": sa.case(
            (fp_col.is_(None) | (fp_col != stmt.excluded.content_fingerprint), stmt.excluded.cta),
            else_=Ad.cta,
        ),
        "landing_url": sa.case(
            (fp_col.is_(None) | (fp_col != stmt.excluded.content_fingerprint), stmt.excluded.landing_url),
            else_=Ad.landing_url,
        ),
        "landing_domain": sa.case(
            (fp_col.is_(None) | (fp_col != stmt.excluded.content_fingerprint), stmt.excluded.landing_domain),
            else_=Ad.landing_domain,
        ),
        "image_url": sa.case(
            (fp_col.is_(None) | (fp_col != stmt.excluded.content_fingerprint), stmt.excluded.image_url),
            else_=Ad.image_url,
        ),
        "video_url": sa.case(
            (fp_col.is_(None) | (fp_col != stmt.excluded.content_fingerprint), stmt.excluded.video_url),
            else_=Ad.video_url,
        ),
        "ad_library_url": sa.case(
            (fp_col.is_(None) | (fp_col != stmt.excluded.content_fingerprint), stmt.excluded.ad_library_url),
            else_=Ad.ad_library_url,
        ),
        "platforms": sa.case(
            (fp_col.is_(None) | (fp_col != stmt.excluded.content_fingerprint), stmt.excluded.platforms),
            else_=Ad.platforms,
        ),
        "languages": sa.case(
            (fp_col.is_(None) | (fp_col != stmt.excluded.content_fingerprint), stmt.excluded.languages),
            else_=Ad.languages,
        ),
        "country": sa.case(
            (fp_col.is_(None) | (fp_col != stmt.excluded.content_fingerprint), stmt.excluded.country),
            else_=Ad.country,
        ),
        "spend_lower": sa.case(
            (fp_col.is_(None) | (fp_col != stmt.excluded.content_fingerprint), stmt.excluded.spend_lower),
            else_=Ad.spend_lower,
        ),
        "spend_upper": sa.case(
            (fp_col.is_(None) | (fp_col != stmt.excluded.content_fingerprint), stmt.excluded.spend_upper),
            else_=Ad.spend_upper,
        ),
        "impressions_lower": sa.case(
            (fp_col.is_(None) | (fp_col != stmt.excluded.content_fingerprint), stmt.excluded.impressions_lower),
            else_=Ad.impressions_lower,
        ),
        "impressions_upper": sa.case(
            (fp_col.is_(None) | (fp_col != stmt.excluded.content_fingerprint), stmt.excluded.impressions_upper),
            else_=Ad.impressions_upper,
        ),
        "currency": sa.case(
            (fp_col.is_(None) | (fp_col != stmt.excluded.content_fingerprint), stmt.excluded.currency),
            else_=Ad.currency,
        ),
        "raw_json": sa.case(
            (fp_col.is_(None) | (fp_col != stmt.excluded.content_fingerprint), stmt.excluded.raw_json),
            else_=Ad.raw_json,
        ),
    }
    stmt = stmt.on_conflict_do_update(
        index_elements=[Ad.meta_ad_id],  # unique index uq_ads_meta_ad_id
        set_=update_cols,
    ).returning(text("(xmax = 0) AS inserted"))
    # Execute via the session's connection: Session.execute filters
    # RETURNING down to ORM-mapped columns, dropping the text() label.
    conn = await session.connection()
    result = await conn.execute(stmt)
    inserted = 0
    for row in result:
        if row.inserted:
            inserted += 1
    updated = len(values) - inserted
    # Expire ORM identity map so later reads in this session see fresh DB state.
    # Must happen for both inserts and updates (expire_on_commit=False).
    if inserted > 0 or updated > 0:
        for obj in list(session.identity_map.values()):
            if isinstance(obj, Ad):
                session.expire(obj)
    logger.debug(
        "upsert_ads batch: %d ads (inserted=%d, updated=%d)",
        len(values), inserted, updated,
    )
    return inserted, updated