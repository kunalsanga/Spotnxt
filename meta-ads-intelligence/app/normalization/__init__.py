"""Normalizers: raw Meta response -> :class:`~app.normalization.ads.NormalizedAd`.

Two normalizers:

- :func:`normalize_internal_ad` - for the undocumented internal GraphQL
  endpoint (the primary commercial-ad source). Handles the "live flat"
  format, the "cards" format and the legacy ``ad_creative_*`` array
  format.
- :func:`normalize_graph_ad` - for the official ``ads_archive`` Graph API
  response shape.

Both are defensive: any missing/malformed field degrades to ``None``
instead of raising, and ads without an ID are dropped by the caller.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from urllib.parse import urlparse
from typing import Any

from app.normalization.ads import NormalizedAd

_NUM_MULTIPLIERS = {"K": 1_000, "M": 1_000_000, "B": 1_000_000_000}


def _first_key(data: dict[str, Any], *keys: str) -> Any:
    """Return the first present value among *keys* (snake/camel tolerant)."""
    for key in keys:
        if key in data and data[key] not in (None, ""):
            return data[key]
    return None


def _as_str(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, dict):
        text = value.get("text")
        return str(text) if text is not None else None
    return str(value)


def _parse_date(value: Any) -> date | None:
    if value is None:
        return None
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(int(value)).date()
        if isinstance(value, str):
            cleaned = value.replace("Z", "+00:00")
            dt = datetime.fromisoformat(cleaned)
            return dt.date()
    except (ValueError, TypeError, OverflowError):
        return None
    return None


def _parse_range_text(text: str, is_impressions: bool = False) -> tuple[int | None, int | None]:
    """Parse '9K-10K' / '>1M' style strings into (lower, upper)."""
    parts = re.findall(r"[\d,.]+[KMB]?", text)
    values: list[int] = []
    for part in parts:
        suffix = part[-1].upper() if part[-1].upper() in _NUM_MULTIPLIERS else ""
        num_str = part[:-1] if suffix else part
        num_str = num_str.replace(",", "")
        try:
            num = float(num_str)
            if suffix:
                num *= _NUM_MULTIPLIERS[suffix]
            values.append(int(num))
        except ValueError:
            continue
    if len(values) >= 2:
        return values[0], values[1]
    if len(values) == 1:
        # ">1M" expresses a lower bound only (upper unknown).
        if is_impressions or text.strip().startswith(">"):
            return values[0], None
        return values[0], values[0]
    return None, None


def _extract_landing_domain(url: str | None) -> str | None:
    if not url:
        return None
    try:
        parsed = urlparse(url)
        host = parsed.hostname or parsed.netloc
        if host and host.startswith("www."):
            host = host[4:]
        return host or None
    except ValueError:
        return None


def _normalize_platforms(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    out: list[str] = []
    for item in value:
        if isinstance(item, str):
            out.append(item.strip().lower())
    # De-duplicate preserving order
    return list(dict.fromkeys(out))


def _creative_from_flat(data: dict[str, Any]) -> dict[str, Any]:
    """Extract a creative dict from the 'live flat' response format."""
    videos = data.get("videos") or []
    images = data.get("images") or []
    first_video = videos[0] if isinstance(videos, list) and videos else {}
    first_image = images[0] if isinstance(images, list) and images else {}
    video_hd = first_video.get("video_hd_url") if isinstance(first_video, dict) else None
    video_sd = first_video.get("video_sd_url") if isinstance(first_video, dict) else None
    thumb = first_video.get("video_preview_image_url") if isinstance(first_video, dict) else None
    image_url = (
        first_image.get("original_image_url")
        or first_image.get("resized_image_url")
        if isinstance(first_image, dict)
        else None
    )
    image_urls: list[str] = []
    for img in images:
        if isinstance(img, dict) and (img.get("original_image_url") or img.get("resized_image_url")):
            image_urls.append(img.get("original_image_url") or img.get("resized_image_url"))
    return {
        "body": _as_str(data.get("body")),
        "caption": data.get("caption"),
        "description": data.get("link_description"),
        "title": data.get("title"),
        "link_url": data.get("link_url"),
        "image_url": image_url,
        "image_urls": image_urls,
        "video_url": video_hd or video_sd,
        "thumbnail_url": thumb,
        "cta_text": data.get("cta_text"),
        "cta_type": data.get("cta_type"),
    }


def _creatives_from_raw(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Return a list of creative dicts from any supported format."""
    cards = data.get("cards") or []
    if cards:
        out = []
        for card in cards:
            if not isinstance(card, dict):
                continue
            out.append(
                {
                    "body": _as_str(card.get("body")),
                    "caption": card.get("caption") or data.get("caption"),
                    "description": card.get("link_description"),
                    "title": card.get("title"),
                    "link_url": card.get("link_url"),
                    "image_url": card.get("resized_image_url") or card.get("original_image_url"),
                    "image_urls": [card.get("original_image_url") or card.get("resized_image_url")]
                    if card.get("original_image_url") or card.get("resized_image_url")
                    else [],
                    "video_url": card.get("video_hd_url") or card.get("video_sd_url"),
                    "thumbnail_url": card.get("video_preview_image_url"),
                    "cta_text": card.get("cta_text") or data.get("cta_text"),
                    "cta_type": card.get("cta_type"),
                }
            )
        return out

    has_flat = (
        data.get("body") is not None
        or data.get("title") is not None
        or data.get("videos") is not None
        or data.get("images") is not None
    )
    if has_flat:
        return [_creative_from_flat(data)]

    # Legacy: ad_creative_bodies / ad_creative_link_titles arrays.
    bodies = data.get("ad_creative_bodies") or data.get("adCreativeBodies") or []
    titles = data.get("ad_creative_link_titles") or data.get("adCreativeLinkTitles") or []
    descriptions = (
        data.get("ad_creative_link_descriptions") or data.get("adCreativeLinkDescriptions") or []
    )
    captions = data.get("ad_creative_link_captions") or data.get("adCreativeLinkCaptions") or []
    cta_types = data.get("call_to_action_types") or data.get("callToActionTypes") or []
    out = []
    snapshot_cards = (data.get("snapshot") or {}).get("cards") or []
    for i in range(max(len(bodies), len(titles), 1)):
        card = snapshot_cards[i] if isinstance(snapshot_cards, list) and i < len(snapshot_cards) else {}
        out.append(
            {
                "body": bodies[i] if i < len(bodies) else None,
                "caption": captions[i] if i < len(captions) else None,
                "description": descriptions[i] if i < len(descriptions) else None,
                "title": titles[i] if i < len(titles) else None,
                "link_url": card.get("link_url") if isinstance(card, dict) else None,
                "image_url": card.get("resized_image_url") or card.get("original_image_url")
                if isinstance(card, dict)
                else None,
                "image_urls": [
                    card.get("original_image_url") or card.get("resized_image_url")
                ]
                if isinstance(card, dict)
                and (card.get("original_image_url") or card.get("resized_image_url"))
                else [],
                "video_url": card.get("video_hd_url") or card.get("video_sd_url")
                if isinstance(card, dict)
                else None,
                "thumbnail_url": card.get("video_preview_image_url") if isinstance(card, dict) else None,
                "cta_text": card.get("cta_text") or data.get("cta_text") if isinstance(card, dict) else data.get("cta_text"),
                "cta_type": card.get("cta_type") or (cta_types[0] if cta_types else None)
                if isinstance(card, dict)
                else (cta_types[0] if cta_types else None),
            }
        )
    return out


def _parse_spend(data: dict[str, Any]) -> tuple[Any, Any, Any]:
    spend_data = data.get("spend") or data.get("spendWithIndex") or {}
    if not spend_data:
        return None, None, None
    if isinstance(spend_data, str):
        lower, upper = _parse_range_text(spend_data)
        return lower, upper, data.get("currency")
    if isinstance(spend_data, dict):
        return (
            spend_data.get("lower_bound") or spend_data.get("lowerBound"),
            spend_data.get("upper_bound") or spend_data.get("upperBound"),
            data.get("currency"),
        )
    return None, None, None


def _parse_impressions(data: dict[str, Any]) -> tuple[Any, Any]:
    imp = data.get("impressions") or data.get("impressionsWithIndex") or {}
    if not imp:
        return None, None
    if isinstance(imp, str):
        return _parse_range_text(imp, is_impressions=True)
    if isinstance(imp, dict):
        lower = imp.get("lower_bound") or imp.get("lowerBound")
        upper = imp.get("upper_bound") or imp.get("upperBound")
        if lower is None and upper is None:
            imp_text = imp.get("impressions_text") or imp.get("impressionsText")
            if imp_text:
                return _parse_range_text(str(imp_text), is_impressions=True)
        return lower, upper
    return None, None


def normalize_internal_ad(raw: dict[str, Any], country: str | None = None) -> NormalizedAd:
    """Normalize a raw ad dict from the internal GraphQL endpoint."""
    meta_ad_id = str(
        raw.get("id")
        or raw.get("adArchiveID")
        or raw.get("ad_archive_id")
        or raw.get("ad_archive")
        or ""
    )
    if not meta_ad_id:
        raise ValueError("ad record has no id / ad_archive_id")

    page_data = raw.get("page") or raw.get("pageInfo") or {}
    if page_data and isinstance(page_data, dict):
        page_id = page_data.get("id")
        page_name = page_data.get("name")
    else:
        page_id = raw.get("page_id")
        page_name = raw.get("page_name")

    creatives = _creatives_from_raw(raw)
    primary = next((c for c in creatives if c.get("body")), creatives[0] if creatives else {})
    image_urls: list[str] = []
    for c in creatives:
        for u in c.get("image_urls") or []:
            if u and u not in image_urls:
                image_urls.append(u)
    video_url = next((c.get("video_url") for c in creatives if c.get("video_url")), None)
    landing_url = next((c.get("link_url") for c in creatives if c.get("link_url")), None)

    spend_lower, spend_upper, currency = _parse_spend(raw)
    imp_lower, imp_upper = _parse_impressions(raw)

    is_active = raw.get("is_active") or raw.get("isActive")
    status: str | None = None
    if is_active is not None:
        status = "ACTIVE" if is_active is True or str(is_active).lower() == "true" else "INACTIVE"
    status = status or _as_str(raw.get("ad_status") or raw.get("adStatus"))

    media_type = _as_str(raw.get("media_type") or raw.get("mediaType"))
    if not media_type:
        media_type = "VIDEO" if video_url else ("IMAGE" if image_urls else None)

    return NormalizedAd(
        meta_ad_id=meta_ad_id,
        page_id=_as_str(page_id),
        page_name=_as_str(page_name),
        status=status,
        started_date=_parse_date(
            raw.get("ad_delivery_start_time") or raw.get("startDate") or raw.get("start_date")
        ),
        ended_date=_parse_date(
            raw.get("ad_delivery_stop_time") or raw.get("endDate") or raw.get("end_date")
        ),
        primary_text=primary.get("body"),
        headline=primary.get("title"),
        description=primary.get("description"),
        cta=primary.get("cta_text") or primary.get("cta_type"),
        landing_url=landing_url,
        landing_domain=_extract_landing_domain(landing_url),
        platforms=_normalize_platforms(
            raw.get("publisher_platforms") or raw.get("publisherPlatforms") or raw.get("publisher_platform")
        ),
        languages=[str(l) for l in (raw.get("languages") or [])],
        country=country,
        media_type=media_type,
        image_urls=image_urls,
        video_url=video_url,
        spend={"lower": spend_lower, "upper": spend_upper, "currency": currency}
        if spend_lower is not None or spend_upper is not None
        else None,
        impressions={"lower": imp_lower, "upper": imp_upper}
        if imp_lower is not None or imp_upper is not None
        else None,
        raw_data=raw,
    )


def normalize_graph_ad(raw: dict[str, Any], country: str | None = None) -> NormalizedAd:
    """Normalize an ad from the official Graph API (ads_archive) shape."""
    meta_ad_id = str(raw.get("id") or "")
    if not meta_ad_id:
        raise ValueError("ad record has no id")

    bodies = raw.get("ad_creative_bodies") or []
    titles = raw.get("ad_creative_link_titles") or []
    descriptions = raw.get("ad_creative_link_descriptions") or []
    captions = raw.get("ad_creative_link_captions") or []
    cta_types = raw.get("call_to_action_types") or []

    spend_data = raw.get("spend") or {}
    spend_lower = spend_data.get("lower_bound") if isinstance(spend_data, dict) else None
    spend_upper = spend_data.get("upper_bound") if isinstance(spend_data, dict) else None
    imp_data = raw.get("impressions") or {}
    imp_lower = imp_data.get("lower_bound") if isinstance(imp_data, dict) else None
    imp_upper = imp_data.get("upper_bound") if isinstance(imp_data, dict) else None

    return NormalizedAd(
        meta_ad_id=meta_ad_id,
        page_id=_as_str(raw.get("page_id")),
        page_name=_as_str(raw.get("page_name")),
        status=_as_str(raw.get("ad_active_status")) or "ACTIVE" if raw.get("is_active") else None,
        started_date=_parse_date(raw.get("ad_delivery_start_time")),
        ended_date=_parse_date(raw.get("ad_delivery_stop_time")),
        primary_text=bodies[0] if bodies else None,
        headline=titles[0] if titles else None,
        description=descriptions[0] if descriptions else None,
        cta=cta_types[0] if cta_types else None,
        landing_url=None,
        landing_domain=None,
        platforms=_normalize_platforms(raw.get("publisher_platforms")),
        languages=[str(l) for l in (raw.get("languages") or [])],
        country=country,
        media_type=_as_str(raw.get("media_type")),
        image_urls=[],
        video_url=None,
        spend={"lower": spend_lower, "upper": spend_upper, "currency": raw.get("currency")}
        if spend_lower is not None or spend_upper is not None
        else None,
        impressions={"lower": imp_lower, "upper": imp_upper}
        if imp_lower is not None or imp_upper is not None
        else None,
        raw_data=raw,
    )