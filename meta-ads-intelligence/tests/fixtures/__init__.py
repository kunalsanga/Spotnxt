"""Builders for realistic raw Meta ad-library responses.

These mirror the shapes the internal GraphQL endpoint returns so the
normalizer and source are exercised for real:
- "live flat" ad dicts (videos[]/images[]/body dict)
- "cards" format
- legacy ad_creative_* arrays (official API style)
- full search responses with page_info
- GraphQL error envelopes
"""
from __future__ import annotations

from typing import Any


def internal_ad(
    ad_id: str | int,
    *,
    page_id: str = "100000000000001",
    page_name: str = "Acme Corp",
    active: bool = True,
    media_type: str = "IMAGE",
    start: str = "2026-01-15T00:00:00+0000",
    stop: str | None = None,
    body: str | None = None,
    include_video: bool = False,
) -> dict[str, Any]:
    ad_id = str(ad_id)
    ad: dict[str, Any] = {
        "id": ad_id,
        "page_id": page_id,
        "page_name": page_name,
        "page_profile_uri": f"https://www.facebook.com/{page_id}",
        "page_like_count": 12000,
        "is_active": active,
        "ad_status": "ACTIVE" if active else "INACTIVE",
        "ad_delivery_start_time": start,
        "ad_delivery_stop_time": stop,
        "body": {"text": body or f"Primary text for ad {ad_id}. Buy now, limited offer!"},
        "title": f"Headline {ad_id}",
        "link_description": "Description for ad " + ad_id,
        "link_url": f"https://shop.example.com/p/{ad_id}",
        "caption": "shop.example.com",
        "cta_text": "Shop Now",
        "cta_type": "SHOP_NOW",
        "videos": [],
        "images": [
            {
                "original_image_url": f"https://scontent.example.net/v/t39.35426-6/{ad_id}_n.jpg",
                "resized_image_url": f"https://scontent.example.net/v/t39.35426-6/{ad_id}_rsz.jpg",
            }
        ],
        "publisher_platforms": ["facebook", "instagram"],
        "languages": ["en"],
        "currency": "USD",
        "spend": {"lower_bound": "1000", "upper_bound": "5000"},
        "impressions": {"lower_bound": "10000", "upper_bound": "50000"},
        "media_type": media_type,
        "page_categories": [],
    }
    if include_video:
        ad["videos"] = [
            {
                "video_hd_url": f"https://video.example.net/{ad_id}_hd.mp4",
                "video_sd_url": f"https://video.example.net/{ad_id}_sd.mp4",
                "video_preview_image_url": f"https://video.example.net/{ad_id}_thumb.jpg",
            }
        ]
        ad["images"] = []
        ad["media_type"] = "VIDEO"
    return ad


def cards_ad(
    ad_id: str | int,
    *,
    page_id: str = "100000000000001",
    page_name: str = "Acme Corp",
) -> dict[str, Any]:
    """Ad in the 'cards' format (multi-creative snapshots)."""
    ad_id = str(ad_id)
    return {
        "id": ad_id,
        "page_id": page_id,
        "page_name": page_name,
        "is_active": True,
        "ad_status": "ACTIVE",
        "ad_delivery_start_time": "2026-02-01T00:00:00+0000",
        "ad_delivery_stop_time": None,
        "cards": [
            {
                "body": {"text": f"Card one body for {ad_id}"},
                "title": f"Card one title {ad_id}",
                "link_description": "Card one description",
                "link_url": f"https://one.example.com/{ad_id}",
                "original_image_url": f"https://scontent.example.net/c1_{ad_id}.jpg",
                "resized_image_url": f"https://scontent.example.net/c1_{ad_id}_r.jpg",
                "cta_text": "Learn More",
                "cta_type": "LEARN_MORE",
            },
            {
                "body": {"text": f"Card two body for {ad_id}"},
                "title": f"Card two title {ad_id}",
                "link_url": f"https://two.example.com/{ad_id}",
                "original_image_url": f"https://scontent.example.net/c2_{ad_id}.jpg",
                "cta_text": "Sign Up",
                "cta_type": "SIGN_UP",
            },
        ],
        "publisher_platforms": ["facebook"],
        "languages": ["en"],
        "currency": "USD",
        "spend": {"lower_bound": "500", "upper_bound": "2000"},
        "impressions": {"lower_bound": "5000", "upper_bound": "20000"},
        "media_type": "IMAGE",
    }


def legacy_ad(ad_id: str | int, *, page_id: str = "100000000000001") -> dict[str, Any]:
    """Official API / legacy shape: ad_creative_* arrays."""
    ad_id = str(ad_id)
    return {
        "id": ad_id,
        "page_id": page_id,
        "page_name": "Acme Corp",
        "is_active": True,
        "ad_active_status": "ACTIVE",
        "ad_delivery_start_time": "2026-03-01T00:00:00+0000",
        "ad_delivery_stop_time": None,
        "ad_creative_bodies": [f"Legacy body {ad_id}"],
        "ad_creative_link_titles": [f"Legacy title {ad_id}"],
        "ad_creative_link_descriptions": [f"Legacy description {ad_id}"],
        "ad_creative_link_captions": ["shop.example.com"],
        "call_to_action_types": ["SHOP_NOW"],
        "publisher_platforms": ["facebook", "messenger"],
        "languages": ["en", "es"],
        "media_type": "IMAGE",
        "currency": "USD",
        "spend": {"lower_bound": "100", "upper_bound": "400"},
        "impressions": {"lower_bound": "1000", "upper_bound": "5000"},
    }


def search_response(
    ads: list[dict[str, Any]],
    *,
    has_next: bool = False,
    end_cursor: str | None = None,
) -> dict[str, Any]:
    """Full GraphQL payload as returned by AdLibrarySearchPaginationQuery."""
    return {
        "data": {
            "ad_library_main": {
                "search_results_connection": {
                    "edges": [{"node": {"collated_results": [{"snapshot": ad}]}} for ad in ads],
                    "page_info": {
                        "has_next_page": has_next,
                        "end_cursor": end_cursor,
                    },
                }
            }
        }
    }


def graphql_error(code: int, message: str) -> dict[str, Any]:
    return {"errors": [{"code": code, "message": message}]}


def empty_search_response() -> dict[str, Any]:
    return search_response([], has_next=False)


HOME_HTML_WITH_LSD = (
    "<html><body>"
    # Real format: ["LSD",[],{"token":"..."},323] — trailing number after }
    '<script>["LSD",[],{"token":"lsd_token_abc123"},323]</script>'
    '<script>"server_revision":99887766</script>'
    '<script>"__spin_t":1700000000</script>'
    '<script>"__spin_b":"trunk"</script>'
    '<script>"__hsi":"72057594037927936"</script>'
    '<script>"__hs":"20476.HYP:comet_plat_default_pkg.2.1...0"</script>'
    '<script>"__dyn":"dxi5a4V98Py0Wq"</script>'
    '<script>"v":"fbece7"</script>'
    "</body></html>"
)

# Alternate format: lsd as an object (seen in some Meta responses)
HOME_HTML_WITH_LSD_OBJECT = (
    '<html><body>'
    '"lsd":{"name":"lsd","value":"lsd_object_token_xyz"}'
    '<script>"server_revision":99887766</script>'
    '<script>"__spin_t":1700000000</script>'
    '<script>"__spin_b":"trunk"</script>'
    '<script>"__hsi":"72057594037927936"</script>'
    '</body></html>'
)