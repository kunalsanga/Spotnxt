"""Data source abstractions.

The service layer depends only on :class:`MetaAdsSource` and
:class:`NormalizedAd`. Concrete sources (internal endpoint, official
Graph API, Apify, browser) can be swapped behind this interface.
"""
from __future__ import annotations

import abc
import json
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from typing import Any

from app.normalization.ads import NormalizedAd


@dataclass
class PageHit:
    """A page/advertiser match from a typeahead-style search."""

    page_id: str
    page_name: str
    page_url: str | None = None
    page_alias: str | None = None
    page_like_count: int | None = None
    category: str | None = None
    page_description: str | None = None


@dataclass
class BrandReference:
    """A resolved brand identity that a source can paginate ads for.

    ``resolution_*`` fields are the legacy name-scoring metadata kept for
    backward compatibility; ``brand_verification_*`` / ``brand_match_confidence``
    carry the multi-signal verification result (CONFIRMED/REVIEW/REJECTED).
    ``alternatives`` lists the ranked candidate pages for audit/review.
    """

    page_id: str
    page_name: str
    page_url: str | None = None
    source: str = "internal"
    resolution_status: str | None = None
    resolution_score: float | None = None
    resolution_reason: str | None = None
    brand_verification_status: str | None = None
    brand_match_confidence: float | None = None
    brand_verification_reason: str | None = None
    alternatives: list[dict[str, Any]] | None = None
    # Signals from the SELECTED page, carried for D2C qualification.
    page_category: str | None = None
    page_description: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "page_id": self.page_id,
            "page_name": self.page_name,
            "page_url": self.page_url,
            "source": self.source,
            "resolution_status": self.resolution_status,
            "resolution_score": self.resolution_score,
            "resolution_reason": self.resolution_reason,
            "brand_verification_status": self.brand_verification_status,
            "brand_match_confidence": self.brand_match_confidence,
            "brand_verification_reason": self.brand_verification_reason,
            "alternatives": self.alternatives,
            "page_category": self.page_category,
            "page_description": self.page_description,
        }


@dataclass
class AdBatch:
    """One page of results from a source."""

    ads: list[NormalizedAd] = field(default_factory=list)
    page_number: int = 1
    has_next_page: bool = False
    end_cursor: str | None = None
    raw: dict[str, Any] | None = None
    error: str | None = None


class SourceError(Exception):
    """Base error for data-source failures."""


class SourceRateLimitError(SourceError):
    """Raised when the source explicitly reports rate limiting."""

    def __init__(self, message: str = "Rate limited by source", retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class SourceAuthError(SourceError):
    """Raised when the source requires (re)authentication that failed."""


class MetaAdsSource(abc.ABC):
    """Interface every data source must implement."""

    name: str = "abstract"

    @abc.abstractmethod
    async def resolve_brand(
        self, name: str, country: str, page_id: str | None = None
    ) -> BrandReference:
        """Resolve a brand name to a page identity the source can query.

        Raises SourceError if the brand cannot be resolved.
        """

    @abc.abstractmethod
    def iter_brand_ads(
        self,
        brand: BrandReference,
        country: str,
        max_ads: int | None = None,
        max_pages: int | None = None,
    ) -> AsyncIterator[AdBatch]:
        """Yield :class:`AdBatch` pages of ads for a brand.

        The iterator is resumable at page boundaries: if the caller stops
        early, already-yielded pages have been returned (and, in the
        pipeline, persisted) - a later re-run can re-request from where
        it left off via ``end_cursor``.
        """

    async def close(self) -> None:
        """Release any resources (HTTP clients)."""

    @abc.abstractmethod
    def metrics(self):
        """Return the source's request metrics object (RequestMetrics)."""


# ---------------------------------------------------------------------------
# HTTP transport abstraction
# ---------------------------------------------------------------------------


@dataclass
class HttpResponse:
    status_code: int
    headers: Mapping[str, str]
    text: str
    content: bytes | None = None  # raw bytes for binary analysis

    def header(self, name: str) -> str | None:
        for key, value in self.headers.items():
            if key.lower() == name.lower():
                return value
        return None

    def json(self) -> Any:
        return json.loads(self.text)


class HttpTransport(abc.ABC):
    """Minimal async HTTP transport. httpx by default, curl_cffi optional."""

    @abc.abstractmethod
    async def request(
        self,
        method: str,
        url: str,
        *,
        params: Mapping[str, Any] | None = None,
        data: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
        timeout: float | None = None,
    ) -> HttpResponse:
        """Perform a request and return a normalized HttpResponse."""

    @abc.abstractmethod
    async def close(self) -> None: ...


class HttpxTransport(HttpTransport):
    """httpx-based transport (fallback).  Note: httpx has a detectable
    TLS fingerprint that Meta may flag.  Prefer curl_cffi for live
    scraping.  This transport is only used for tests or when curl_cffi
    is not installed.
    """

    def __init__(self, proxy: str | None = None, timeout: float = 30.0) -> None:
        import httpx

        self._timeout = timeout
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout),
            follow_redirects=True,
            proxy=proxy,
            headers={
                "accept-language": "en-US,en;q=0.9",
                "user-agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36"
                ),
            },
        )

    async def request(
        self,
        method: str,
        url: str,
        *,
        params=None,
        data=None,
        headers=None,
        timeout: float | None = None,
    ) -> HttpResponse:
        response = await self._client.request(
            method,
            url,
            params=params,
            data=data,
            headers=headers,
            timeout=timeout or self._timeout,
        )
        return HttpResponse(
            status_code=response.status_code,
            headers=dict(response.headers),
            text=response.text,
            content=response.content,
        )

    async def close(self) -> None:
        await self._client.aclose()


class CurlCffiTransport(HttpTransport):
    """curl_cffi transport with Chrome TLS impersonation.

    Provides Chrome-like TLS fingerprint that bypasses Meta's TLS-based
    bot detection.  The ``impersonate`` parameter tells curl_cffi to use
    a TLS/JA3 fingerprint matching a real Chrome installation.
    """

    def __init__(self, proxy: str | None = None, timeout: float = 30.0) -> None:
        try:
            from curl_cffi.requests import AsyncSession
        except ImportError as exc:  # pragma: no cover - env dependent
            raise ImportError(
                "curl_cffi is not installed. Run `pip install curl_cffi` "
                "or set META_INTERNAL_TRANSPORT=httpx."
            ) from exc
        self._timeout = timeout
        # impersonate="chrome" gives us a Chrome-like JA3/TLS fingerprint
        # and HTTP/2 settings, matching what a real browser sends.
        self._session = AsyncSession(impersonate="chrome131")

    async def request(
        self,
        method: str,
        url: str,
        *,
        params=None,
        data=None,
        headers=None,
        timeout: float | None = None,
    ) -> HttpResponse:
        response = await self._session.request(
            method,
            url,
            params=params,
            data=data,
            headers=headers,
            timeout=timeout or self._timeout,
        )
        return HttpResponse(
            status_code=response.status_code,
            headers=dict(response.headers),
            text=response.text,
            content=getattr(response, "content", None),
        )

    async def close(self) -> None:
        await self._session.close()


def build_transport(kind: str, proxy: str | None = None, timeout: float = 30.0) -> HttpTransport:
    """Factory for transports. ``kind`` is ``httpx`` or ``curl_cffi``.

    Note: httpx has a detectable TLS fingerprint that Meta may flag.
    curl_cffi provides Chrome-like TLS impersonation (requires: pip install curl_cffi).
    """
    if kind == "curl_cffi":
        return CurlCffiTransport(proxy=proxy, timeout=timeout)
    if kind == "httpx":
        return HttpxTransport(proxy=proxy, timeout=timeout)
    raise ValueError(
        f"Unknown transport kind: {kind!r}. Use 'httpx' or 'curl_cffi'."
    )