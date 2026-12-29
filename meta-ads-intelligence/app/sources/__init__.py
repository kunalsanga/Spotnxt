"""Data sources package.

Registry factory for the source chain:

    1. meta_internal  - undocumented internal endpoint (primary, data_source="live")
    2. meta_graph     - official Graph API (EU + political enrichment)
    3. fixture        - deterministic fixture data (benchmarks/tests)

Future tiers (ApifySource, BrowserSource) plug in behind
:class:`~app.sources.base.MetaAdsSource` without touching the rest of
the application.
"""
from __future__ import annotations

from app.sources.base import (
    AdBatch,
    BrandReference,
    HttpTransport,
    HttpResponse,
    MetaAdsSource,
    PageHit,
    SourceAuthError,
    SourceError,
    SourceRateLimitError,
    build_transport,
)

__all__ = [
    "AdBatch",
    "BrandReference",
    "HttpTransport",
    "HttpResponse",
    "MetaAdsSource",
    "PageHit",
    "SourceAuthError",
    "SourceError",
    "SourceRateLimitError",
    "build_transport",
]


def create_source(kind: str, settings: Settings | None = None, **kwargs) -> MetaAdsSource:
    """Factory used by CLI/benchmark. ``kind``: internal|graph|fixture.

    ``settings`` is passed to source constructors so they can create the
    GlobalMetaController if needed.
    """
    if kind == "internal":
        from app.sources.meta_internal import MetaInternalSource

        return MetaInternalSource(settings=settings, **kwargs)
    if kind == "graph":
        from app.sources.meta_graph import MetaGraphSource

        return MetaGraphSource(settings=settings, **kwargs)
    if kind == "fixture":
        from app.sources.fixture import FixtureSource

        return FixtureSource(**kwargs)
    raise ValueError(f"Unknown source kind: {kind}")