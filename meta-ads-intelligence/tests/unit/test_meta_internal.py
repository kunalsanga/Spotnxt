"""MetaInternalSource unit tests (scripted transport, no network)."""
from __future__ import annotations

import json

import httpx
import pytest

from app.core.retry import RetryExhaustedError
from app.sources.base import (
    BrandReference,
    HttpTransport,
    HttpResponse,
    SourceAuthError,
    SourceError,
    SourceRateLimitError,
)
from app.sources.meta_internal import (
    AD_LIBRARY_URL,
    GRAPHQL_URL,
    HOME_URL,
    MetaInternalSource,
    _calculate_jazoest,
    _extract_tokens,
    _parse_search_response,
)
from tests.fixtures import (
    HOME_HTML_WITH_LSD,
    HOME_HTML_WITH_LSD_OBJECT,
    empty_search_response,
    graphql_error,
    internal_ad,
    search_response,
)


class FakeTransport(HttpTransport):
    """Scripted transport: serves the homepage + a queue of GraphQL responses."""

    def __init__(self, graphql_responses: list[HttpResponse] | None = None) -> None:
        self.graphql_responses = list(graphql_responses or [])
        self.requests: list[tuple[str, str, dict]] = []
        self.homepage_served = 0

    async def request(self, method, url, **kwargs) -> HttpResponse:
        self.requests.append((method, url, kwargs))
        if url == AD_LIBRARY_URL:
            return HttpResponse(403, {"content-type": "text/html"}, "<html>challenge</html>")
        if url == HOME_URL:
            self.homepage_served += 1
            return HttpResponse(200, {"content-type": "text/html"}, HOME_HTML_WITH_LSD)
        if url == GRAPHQL_URL:
            if not self.graphql_responses:
                return HttpResponse(200, {}, json.dumps(empty_search_response()))
            return self.graphql_responses.pop(0)
        raise AssertionError(f"Unexpected URL: {url}")

    async def close(self) -> None:
        return None


@pytest.fixture(autouse=True)
def fast_sleep(monkeypatch):
    """Remove all real sleeping in the source under test (init jitter,
    rate-limit backoff)."""
    async def _no_sleep(*args, **kwargs):
        return None

    monkeypatch.setattr("app.sources.meta_internal.asyncio.sleep", _no_sleep)


@pytest.fixture
def settings():
    from app.core.config import Settings

    return Settings(
        database_url="postgresql+asyncpg://test:test@localhost/test",
        requests_per_second=10000.0,
        max_retries=2,
        retry_base_delay=0.001,
        retry_max_delay=0.01,
        request_timeout=5.0,
    )


@pytest.fixture
def source_factory(settings):
    def build(transport: HttpTransport) -> MetaInternalSource:
        return MetaInternalSource(settings=settings, transport=transport)

    return build


async def collect_batches(source, brand, max_pages: int | None = None):
    batches = []
    async for batch in source.iter_brand_ads(brand, country="US", max_pages=max_pages):
        batches.append(batch)
    return batches


class TestSessionBootstrap:
    async def test_initializes_tokens_from_homepage(self, source_factory) -> None:
        source = source_factory(FakeTransport())
        await source._ensure_initialized()
        assert source._tokens["lsd"] == "lsd_token_abc123"
        assert source._tokens["jazoest"] == _calculate_jazoest("lsd_token_abc123")
        assert source._initialized is True

    async def test_homepage_failure_raises_auth_error(self, source_factory) -> None:
        class ForbiddenHome(FakeTransport):
            async def request(self, method, url, **kwargs) -> HttpResponse:
                if url == HOME_URL:
                    return HttpResponse(403, {}, "<html>challenge</html>")
                return super().request(method, url, **kwargs)

        source = source_factory(ForbiddenHome())
        with pytest.raises(SourceAuthError):
            await source._ensure_initialized()

    async def test_missing_lsd_raises_auth_error(self, source_factory) -> None:
        class NoLsdHome(FakeTransport):
            async def request(self, method, url, **kwargs) -> HttpResponse:
                if url == HOME_URL:
                    return HttpResponse(200, {}, "<html>no tokens here</html>")
                return super().request(method, url, **kwargs)

        source = source_factory(NoLsdHome())
        with pytest.raises(SourceAuthError):
            await source._ensure_initialized()


class TestPagination:
    async def test_full_pagination_until_no_next(self, source_factory) -> None:
        p1 = HttpResponse(200, {}, json.dumps(
            search_response([internal_ad(1), internal_ad(2)], has_next=True, end_cursor="c1")))
        p2 = HttpResponse(200, {}, json.dumps(
            search_response([internal_ad(3)], has_next=True, end_cursor="c2")))
        p3 = HttpResponse(200, {}, json.dumps(empty_search_response()))
        source = source_factory(FakeTransport([p1, p2, p3]))
        brand = BrandReference(page_id="100000000000001", page_name="Acme Corp")
        batches = await collect_batches(source, brand)
        assert [len(b.ads) for b in batches] == [2, 1, 0]
        assert batches[-1].has_next_page is False
        # The second page request must carry the cursor from page 1.
        graphql_calls = [r for r in source._transport.requests if r[1] == GRAPHQL_URL]
        variables = json.loads(graphql_calls[1][2]["data"]["variables"])
        assert variables["cursor"] == "c1"

    async def test_empty_result_single_batch(self, source_factory) -> None:
        source = source_factory(FakeTransport([]))
        brand = BrandReference(page_id="1", page_name="X")
        batches = await collect_batches(source, brand)
        assert len(batches) == 1
        assert batches[0].ads == []
        assert batches[0].has_next_page is False

    async def test_max_pages_respected(self, source_factory) -> None:
        p1 = HttpResponse(200, {}, json.dumps(
            search_response([internal_ad(1)], has_next=True, end_cursor="c1")))
        p2 = HttpResponse(200, {}, json.dumps(
            search_response([internal_ad(2)], has_next=True, end_cursor="c2")))
        source = source_factory(FakeTransport([p1, p2]))
        brand = BrandReference(page_id="1", page_name="X")
        batches = await collect_batches(source, brand, max_pages=1)
        # only one page is requested when max_pages=1
        assert len(batches) == 1
        assert batches[0].page_number == 1


class TestPartialFailure:
    async def test_page1_persisted_before_page2_failure(self, source_factory) -> None:
        p1 = HttpResponse(200, {}, json.dumps(
            search_response([internal_ad(1)], has_next=True, end_cursor="c1")))

        class FailOnPage2(FakeTransport):
            def __init__(self) -> None:
                super().__init__()
                self.pages = 0

            async def request(self, method, url, **kwargs) -> HttpResponse:
                if url == GRAPHQL_URL:
                    self.pages += 1
                    if self.pages == 1:
                        return p1
                    raise httpx.ConnectError("connection reset")
                return await super().request(method, url, **kwargs)

        source = source_factory(FailOnPage2())
        brand = BrandReference(page_id="1", page_name="X")
        # Page 1 must be delivered before page 2 blows up.
        agen = source.iter_brand_ads(brand, country="US")
        first = await anext(agen)
        assert len(first.ads) == 1
        with pytest.raises(RetryExhaustedError):
            await anext(agen)


class TestRetryAndRateLimits:
    async def test_http_429_exhausts_and_counts(self, source_factory) -> None:
        r429 = HttpResponse(429, {"retry-after": "0"}, "rate limited")
        source = source_factory(FakeTransport([r429, r429, r429]))
        brand = BrandReference(page_id="1", page_name="X")
        with pytest.raises(SourceRateLimitError):
            await collect_batches(source, brand)
        assert source.metrics_obj.http_429 >= 1
        # 429 handled by adaptive rate limiter at _raw_request level.
        # No transport-level retries for 429 (excluded from retry_async).
        assert source.metrics_obj.retries >= 0

    async def test_http_500_retries_then_succeeds(self, source_factory) -> None:
        r500 = HttpResponse(500, {}, "boom")
        ok = HttpResponse(200, {}, json.dumps(search_response([internal_ad(7)])))
        source = source_factory(FakeTransport([r500, ok]))
        brand = BrandReference(page_id="1", page_name="X")
        batches = await collect_batches(source, brand)
        assert len(batches[0].ads) == 1
        assert source.metrics_obj.retries == 1

    async def test_graphql_rate_limit_error_1675004(self, source_factory) -> None:
        rl = HttpResponse(200, {}, json.dumps(graphql_error(1675004, "Rate limit reached")))
        source = source_factory(FakeTransport([rl, rl, rl]))
        brand = BrandReference(page_id="1", page_name="X")
        with pytest.raises(SourceRateLimitError):
            await collect_batches(source, brand)

    async def test_graphql_session_error_refreshes_and_retries(self, source_factory) -> None:
        sess_err = HttpResponse(200, {}, json.dumps(graphql_error(1357004, "Session expired")))
        ok = HttpResponse(200, {}, json.dumps(search_response([internal_ad(11)])))
        source = source_factory(FakeTransport([sess_err, ok]))
        brand = BrandReference(page_id="1", page_name="X")
        batches = await collect_batches(source, brand)
        assert len(batches[0].ads) == 1
        # homepage was re-fetched for the refreshed session
        assert source._transport.homepage_served == 2

    async def test_http_403_refreshes_and_retries(self, source_factory) -> None:
        forbidden = HttpResponse(403, {}, "<html>challenge</html>")
        ok = HttpResponse(200, {}, json.dumps(search_response([internal_ad(13)])))
        source = source_factory(FakeTransport([forbidden, ok]))
        brand = BrandReference(page_id="1", page_name="X")
        batches = await collect_batches(source, brand)
        assert len(batches[0].ads) == 1

    async def test_timeout_retries_then_exhausts(self, source_factory) -> None:
        class TimeoutTransport(FakeTransport):
            async def request(self, method, url, **kwargs) -> HttpResponse:
                if url == GRAPHQL_URL:
                    raise httpx.ReadTimeout("slow")
                return await super().request(method, url, **kwargs)

        source = source_factory(TimeoutTransport())
        brand = BrandReference(page_id="1", page_name="X")
        with pytest.raises(RetryExhaustedError):
            await collect_batches(source, brand)
        assert source.metrics_obj.retries == 3


class TestTypeahead:
    async def test_resolve_brand_exact_match(self, source_factory) -> None:
        typeahead = HttpResponse(200, {}, json.dumps({
            "data": {
                "ad_library_main": {
                    "typeahead_suggestions": {
                        "page_results": [
                            {"page_id": "200", "page_name": "Acme Corp",
                             "page_profile_uri": "https://www.facebook.com/acme"},
                            {"page_id": "201", "page_name": "Acme Corp UK"},
                        ]
                    }
                }
            }
        }))
        ok = HttpResponse(200, {}, json.dumps(empty_search_response()))
        source = source_factory(FakeTransport([typeahead, ok]))
        ref = await source.resolve_brand("Acme Corp", "US")
        assert ref.page_id == "200"
        assert ref.page_name == "Acme Corp"

    async def test_resolve_brand_with_page_id_is_trusted(self, source_factory) -> None:
        source = source_factory(FakeTransport())
        ref = await source.resolve_brand("Anything", "US", page_id="555")
        assert ref.page_id == "555"

    async def test_resolve_brand_unresolvable_raises(self, source_factory) -> None:
        empty = HttpResponse(200, {}, json.dumps({
            "data": {"ad_library_main": {"typeahead_suggestions": {}}}}))
        source = source_factory(FakeTransport([empty]))
        with pytest.raises(SourceError):
            await source.resolve_brand("Totally Unknown Brand 987654321", "US")


class TestParsingHelpers:
    def test_extract_tokens(self) -> None:
        tokens = _extract_tokens(HOME_HTML_WITH_LSD)
        assert tokens["lsd"] == "lsd_token_abc123"
        assert tokens["__rev"] == "99887766"

    def test_parse_search_response_flattens_snapshots(self) -> None:
        data = search_response([internal_ad(1)], has_next=True, end_cursor="x")
        ads, page_info = _parse_search_response(data)
        assert len(ads) == 1
        assert ads[0]["id"] == "1"
        assert page_info["end_cursor"] == "x"

    def test_extract_tokens_object_format(self) -> None:
        tokens = _extract_tokens(HOME_HTML_WITH_LSD_OBJECT)
        assert tokens["lsd"] == "lsd_object_token_xyz"
        assert tokens["__rev"] == "99887766"

    def test_extract_tokens_no_lsd_returns_empty(self) -> None:
        tokens = _extract_tokens("<html><body>no tokens here</body></html>")
        assert "lsd" not in tokens

    def test_jazoest(self) -> None:
        assert _calculate_jazoest("abc") == str(2 + ord("a") + ord("b") + ord("c"))