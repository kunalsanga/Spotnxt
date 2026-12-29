"""Meta Internal HTTP source (undocumented endpoint).

All reverse-engineered detail lives HERE, isolated from the rest of the
application:

- Session bootstrap: GET the logged-out facebook.com homepage (the Ad
  Library page itself answers 403 with a JS challenge to non-browser
  clients) and mine a genuine ``lsd`` token, ``jazoest`` (derived),
  ``__spin_r``/``__rev`` revision, plus cookies set by the server.
  A real ``lsd`` is mandatory - a fabricated one is rejected by Meta
  with a misleading "rate limit" error (code 1675004).
- Requests: POST form-urlencoded to ``/api/graphql/`` with a ``doc_id``
  and a ``variables`` JSON blob (AdLibrarySearchPaginationQuery).
- Pagination: cursor-based via ``page_info.has_next_page/end_cursor``.
- Response: ``for (;;);`` prefixed JSON; errors nested under ``errors``.
- Rate limit: GraphQL error code 1675004 / "rate limit" message.
- Session expiry: error codes 1357004 / 1357001 or "session" message.

RISK: this endpoint is undocumented and can change at any time. See the
README "Known risks" section. The adapter + normalizer are the only
code that must change when Meta's frontend changes.
"""
from __future__ import annotations

import asyncio
import json
import logging
import random
import re
import time
import uuid
from collections.abc import AsyncIterator
from urllib.parse import quote

from app.core.circuit_breaker import CircuitBreaker, CircuitOpenError
from app.core.config import Settings
from app.core.meta_controller import GlobalMetaController
from app.core.rate_limiter import RateLimiter
from app.core.retry import RETRYABLE_STATUS_CODES, RequestMetrics, Timer, retry_async
from app.normalization import normalize_internal_ad
from app.normalization.ads import NormalizedAd
from app.sources.base import (
    AdBatch,
    BrandReference,
    HttpTransport,
    MetaAdsSource,
    PageHit,
    SourceAuthError,
    SourceError,
    SourceRateLimitError,
    build_transport,
)
from app.sources.fingerprint import BrowserFingerprint, generate_fingerprint

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Endpoint constants (verified against the reference implementation, 2026-07)
# ---------------------------------------------------------------------------
BASE_URL = "https://www.facebook.com"
HOME_URL = "https://www.facebook.com/"
AD_LIBRARY_URL = "https://www.facebook.com/ads/library/"
GRAPHQL_URL = "https://www.facebook.com/api/graphql/"

# GraphQL document IDs (may change with Facebook updates). Hardcoded
# fallbacks; the client attempts dynamic extraction on session init.
DOC_ID_SEARCH = "25464068859919530"  # AdLibrarySearchPaginationQuery
DOC_ID_TYPEAHEAD = "9755915494515334"  # useAdLibraryTypeaheadSuggestionDataSourceQuery

FALLBACK_REV = "1033837939"

GRAPHQL_HEADERS = {
    "accept": "*/*",
    "accept-language": "en-US,en;q=0.9",
    "content-type": "application/x-www-form-urlencoded",
    "origin": "https://www.facebook.com",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-origin",
}

# Header bag used for the homepage bootstrap (direct navigation).
INIT_HEADERS = {
    "accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/avif,image/webp,image/apng,*/*;q=0.8,"
        "application/signed-exchange;v=b3;q=0.7"
    ),
    "accept-language": "en-US,en;q=0.9",
    "cache-control": "max-age=0",
    "sec-fetch-dest": "document",
    "sec-fetch-mode": "navigate",
    "sec-fetch-site": "none",
    "sec-fetch-user": "?1",
    "upgrade-insecure-requests": "1",
}

AD_TYPE_URL = {
    "ALL": "all",
    "POLITICAL_AND_ISSUE_ADS": "political_and_issue_ads",
    "HOUSING_ADS": "housing",
    "EMPLOYMENT_ADS": "employment",
    "CREDIT_ADS": "credit",
}


class MetaInternalSource(MetaAdsSource):
    """HTTP client for the undocumented Meta Ad Library GraphQL endpoint."""

    name = "live"

    def __init__(
        self,
        settings: Settings | None = None,
        transport: HttpTransport | None = None,
        rate_limiter: RateLimiter | None = None,
        circuit_breaker: CircuitBreaker | None = None,
        meta_controller: GlobalMetaController | None = None,
        metrics: RequestMetrics | None = None,
    ) -> None:
        from app.core.config import get_settings

        self._settings = settings or get_settings()
        self._fingerprint = generate_fingerprint()
        self._transport = transport or build_transport(
            self._settings.meta_internal_transport,
            proxy=self._settings.meta_internal_proxy,
            timeout=self._settings.request_timeout,
        )
        self._limiter = rate_limiter or RateLimiter(
            rate_per_second=self._settings.requests_per_second,
            min_rate=self._settings.min_rate,
            max_rate=self._settings.max_rate,
            backoff_multiplier=self._settings.backoff_multiplier,
            cooldown_base=self._settings.cooldown_base,
            cooldown_max=self._settings.cooldown_max,
            recovery_factor=self._settings.recovery_factor,
            jitter=self._settings.rate_jitter,
            min_concurrency=self._settings.min_concurrency,
            max_concurrency=self._settings.max_concurrency,
        )
        self._controller = meta_controller or GlobalMetaController(
            base_rate_per_second=self._settings.requests_per_second,
            min_rate_per_second=self._settings.min_rate,
            max_rate_per_second=self._settings.max_rate,
            backoff_multiplier=self._settings.backoff_multiplier,
            cooldown_base=self._settings.cooldown_base,
            cooldown_max=self._settings.cooldown_max,
            recovery_factor=self._settings.recovery_factor,
            jitter=self._settings.rate_jitter,
            min_concurrency=self._settings.min_concurrency,
            max_concurrency=self._settings.max_concurrency,
        )
        self._breaker = circuit_breaker or CircuitBreaker(
            fail_threshold=self._settings.circuit_breaker_fail_threshold,
            cooldown=self._settings.circuit_breaker_cooldown,
            half_open_max_probes=self._settings.circuit_breaker_half_open_probes,
            name="meta_internal",
        )
        self.metrics_obj = metrics or RequestMetrics()

        self._tokens: dict[str, str] = {}
        self._doc_ids: dict[str, str] = {}
        self._initialized = False
        self._init_time: float | None = None
        self._consecutive_refresh_failures = 0
        self._max_refresh_attempts = 3
        self._request_counter = 0
        self._session_age = self._settings.meta_session_max_age

    # ------------------------------------------------------------------
    # Public interface (MetaAdsSource)
    # ------------------------------------------------------------------
    def metrics(self) -> RequestMetrics:
        # Sync lifecycle counters from the circuit breaker.
        self.metrics_obj.circuit_open_count = self._breaker.open_count
        self.metrics_obj.circuit_recovery_count = self._breaker.recovery_count
        # Sync controller stats for reporting
        ctrl_stats = self._controller.stats()
        self.metrics_obj.rate_limit_events = ctrl_stats["rate_limit_events"]
        self.metrics_obj.cooldown_seconds = ctrl_stats["cooldown_seconds"]
        return self.metrics_obj

    async def resolve_brand(
        self, name: str, country: str, page_id: str | None = None
    ) -> BrandReference:
        """Resolve a brand name to a page identity.

        If ``page_id`` is given it is trusted. Otherwise a typeahead
        search is performed and every candidate is scored with the
        multi-signal verifier (name/alias/containment/tokens/category/
        domain). Weak or ambiguous matches are either returned as REVIEW
        or rejected (REJECTED raises :class:`SourceError`) - never
        silently accepted.
        """
        if page_id:
            return BrandReference(
                page_id=str(page_id), page_name=name, source=self.name,
                resolution_status="resolved", resolution_score=1.0,
                resolution_reason="page_id provided directly",
                brand_verification_status="CONFIRMED",
                brand_match_confidence=1.0,
                brand_verification_reason="page_id provided directly",
            )
        pages = await self.search_pages(name, country)
        if not pages:
            raise SourceError(f"Could not resolve brand {name!r} in {country} via typeahead")

        from app.services.brand_resolution import VerificationStatus, verify_brand

        min_confidence = self._settings.brand_resolution_min_confidence
        confirm_threshold = self._settings.brand_verification_confirm_threshold
        review_threshold = self._settings.brand_verification_review_threshold
        verification = verify_brand(
            name,
            pages,
            confirm_threshold=confirm_threshold,
            review_threshold=review_threshold,
        )
        score = verification.confidence
        best = verification.selected_page

        if verification.status == VerificationStatus.REJECTED:
            logger.warning(
                "Rejecting brand %r: best match %r (score=%.2f) below review threshold %.2f. %s",
                name, best.page_name if best else None, score, review_threshold,
                verification.reason,
            )
            raise SourceError(
                f"Brand {name!r} verification REJECTED: best candidate "
                f"'{best.page_name if best else ''}' scored {score:.2f} "
                f"(review threshold {review_threshold:.2f}). {verification.reason}"
            )
        if score < confirm_threshold:
            logger.warning(
                "REVIEW match for %r -> %r (score=%.2f): %s",
                name, best.page_name, score, verification.reason,
            )
        return BrandReference(
            page_id=best.page_id,
            page_name=best.page_name,
            page_url=best.page_url,
            source=self.name,
            resolution_status="resolved",
            resolution_score=score,
            resolution_reason=verification.reason,
            brand_verification_status=verification.status.value,
            brand_match_confidence=score,
            brand_verification_reason=verification.reason,
            alternatives=[alt.as_dict() for alt in verification.alternatives],
            page_category=best.category,
            page_description=best.page_description,
        )

    async def search_pages(self, query: str, country: str = "US") -> list[PageHit]:
        """Search advertisers via the typeahead GraphQL query."""
        await self._ensure_initialized()
        variables = {"queryString": query, "country": country, "adType": "ALL", "isMobile": False}
        doc_id = self._doc_ids.get(
            "useAdLibraryTypeaheadSuggestionDataSourceQuery", DOC_ID_TYPEAHEAD
        )
        payload = self._build_payload(
            doc_id, variables, "useAdLibraryTypeaheadSuggestionDataSourceQuery"
        )
        headers = self._graphql_headers(
            "useAdLibraryTypeaheadSuggestionDataSourceQuery",
            country=country,
            query=query,
        )
        data = await self._graphql_request(payload, headers, friendly="typeahead")
        suggestions = (
            data.get("data", {}).get("ad_library_main", {}).get("typeahead_suggestions") or {}
        )
        if isinstance(suggestions, dict):
            suggestions = suggestions.get("page_results") or []
        elif isinstance(suggestions, list):
            suggestions = suggestions
        else:
            suggestions = []
        pages: list[PageHit] = []
        for item in suggestions:
            if not isinstance(item, dict):
                continue
            pid = item.get("page_id") or item.get("pageID") or item.get("id")
            if not pid:
                continue
            pages.append(
                PageHit(
                    page_id=str(pid),
                    page_name=str(
                        item.get("page_name")
                        or item.get("pageName")
                        or item.get("name")
                        or ""
                    ),
                    page_url=item.get("page_profile_uri") or item.get("pageURL"),
                    page_alias=item.get("page_alias"),
                    page_like_count=item.get("page_like_count"),
                    category=item.get("category") or item.get("page_category"),
                    page_description=item.get("page_description")
                    or item.get("description")
                    or item.get("page_description_text"),
                )
            )
        return pages

    async def iter_brand_ads(
        self,
        brand: BrandReference,
        country: str,
        max_ads: int | None = None,
        max_pages: int | None = None,
    ) -> AsyncIterator[AdBatch]:
        """Paginate ads for a brand. One AdBatch per API page.

        The first batch may be produced even if later pages fail; the
        caller is expected to persist each batch before requesting the
        next, giving partial-failure safety.
        """
        await self._ensure_initialized()
        page_size = self._settings.page_size
        cursor: str | None = None
        session_id = str(uuid.uuid4())
        collation_token = str(uuid.uuid4())
        page_number = 0
        ads_seen = 0

        while True:
            if max_pages is not None and page_number >= max_pages:
                logger.info("brand=%s stopped at max_pages=%d", brand.page_id, max_pages)
                return
            remaining = None
            if max_ads is not None:
                remaining = max_ads - ads_seen
                if remaining <= 0:
                    return
            first = min(page_size, remaining) if remaining is not None else page_size
            page_number += 1

            variables = _search_variables(
                query="",
                country=country,
                page_ids=[brand.page_id],
                first=first,
                search_type="PAGE",
                cursor=cursor,
                session_id=session_id,
                collation_token=collation_token,
                v=self._tokens.get("v", "fbece7"),
            )
            doc_id = self._doc_ids.get("AdLibrarySearchPaginationQuery", DOC_ID_SEARCH)
            payload = self._build_payload(doc_id, variables, "AdLibrarySearchPaginationQuery")
            headers = self._graphql_headers(
                "AdLibrarySearchPaginationQuery", country=country, query=""
            )

            data = await self._graphql_request(payload, headers, friendly="search")

            raw_ads, page_info = _parse_search_response(data)
            batch_ads: list[NormalizedAd] = []
            skipped = 0
            for raw in raw_ads:
                if not isinstance(raw, dict):
                    continue
                try:
                    normalized = normalize_internal_ad(raw, country=country)
                except (ValueError, TypeError):
                    skipped += 1
                    continue
                batch_ads.append(normalized)
                ads_seen += 1

            has_next = bool(
                page_info.get("has_next_page") or page_info.get("hasNextPage")
            )
            end_cursor = page_info.get("end_cursor") or page_info.get("endCursor")

            logger.debug(
                "internal page %d: %d ads (%d skipped), has_next=%s",
                page_number, len(batch_ads), skipped, has_next,
            )
            yield AdBatch(
                ads=batch_ads,
                page_number=page_number,
                has_next_page=has_next,
                end_cursor=end_cursor,
                raw=data,
            )

            if not has_next or not end_cursor:
                return
            cursor = end_cursor

    async def close(self) -> None:
        await self._transport.close()

    # ------------------------------------------------------------------
    # Session management
    # ------------------------------------------------------------------
    async def _ensure_initialized(self) -> None:
        if not self._initialized:
            await self._initialize()
            return
        if time.time() - (self._init_time or 0) > self._session_age:
            logger.info("Internal session stale, refreshing before request")
            refreshed = await self._refresh_session()
            if not refreshed:
                raise SourceAuthError("Failed to refresh stale Meta internal session")

    async def _initialize(self) -> None:
        """Bootstrap a session by loading the facebook.com homepage and
        extracting a genuine lsd token plus server-set cookies.

        First attempts the Ad Library page (returns 403 with JS challenge
        to non-browser clients, but may set useful cookies).  Then falls
        back to the logged-out homepage for the lsd token.
        """
        logger.info("Initializing Meta internal session")
        fp = self._fingerprint
        default_headers = fp.get_default_headers()

        # --- Step 1: try the Ad Library page (sets cookies even on 403) ---
        try:
            ad_resp = await self._raw_request("GET", AD_LIBRARY_URL, headers=default_headers)
            logger.info(
                "bootstrap.step=ad_library_page status=%d content_length=%d",
                ad_resp.status_code, len(ad_resp.text),
            )
        except Exception as exc:
            logger.debug("bootstrap.step=ad_library_page error=%s", exc)

        # --- Step 2: load the homepage to mine lsd token + cookies ---
        response = await self._raw_request("GET", HOME_URL, headers=default_headers)
        logger.info(
            "bootstrap.step=homepage status=%d content_length=%d has_lsd_marker=%s",
            response.status_code,
            len(response.text),
            "LSD" in response.text,
        )
        if response.status_code != 200:
            raise SourceAuthError(
                f"Homepage bootstrap failed (HTTP {response.status_code}) - Meta may be "
                "blocking this client. Consider proxies or the curl_cffi transport."
            )
        html = response.text
        self._tokens = _extract_tokens(html)
        logger.info(
            "bootstrap.tokens_found=%s",
            sorted(self._tokens.keys()),
        )
        if not self._tokens.get("lsd"):
            raise SourceAuthError(
                "Could not extract a genuine lsd token from the facebook.com homepage. "
                "Meta may have changed its page structure."
            )
        self._tokens["jazoest"] = _calculate_jazoest(self._tokens["lsd"])
        self._tokens.setdefault("__spin_t", str(int(time.time())))
        self._tokens.setdefault("__spin_b", "trunk")
        if "__rev" not in self._tokens or "__spin_r" not in self._tokens:
            rev = _extract_revision(html)
            self._tokens.setdefault("__rev", rev or FALLBACK_REV)
            self._tokens.setdefault("__spin_r", rev or FALLBACK_REV)
        self._doc_ids = _extract_doc_ids(html)
        self._initialized = True
        self._init_time = time.time()
        self._consecutive_refresh_failures = 0
        logger.info(
            "bootstrap.complete doc_ids=%s tokens=%s",
            list(self._doc_ids.keys()) if self._doc_ids else "(using hardcoded)",
            [k for k in self._tokens if k not in ("jazoest",)],
        )
        # Small delay before the first GraphQL call to appear human.
        await asyncio.sleep(random.uniform(1.0, 2.0))

    async def _refresh_session(self) -> bool:
        if self._consecutive_refresh_failures >= self._max_refresh_attempts:
            logger.error("Session refresh failed %d consecutive times", self._consecutive_refresh_failures)
            return False
        try:
            self._tokens = {}
            self._initialized = False
            self._breaker.reset()
            await self._initialize()
            self._consecutive_refresh_failures = 0
            return True
        except SourceError:
            self._consecutive_refresh_failures += 1
            return False

    # ------------------------------------------------------------------
    # HTTP plumbing: rate limit -> global controller -> circuit breaker -> transport retry
    # ------------------------------------------------------------------
    async def _raw_request(self, method: str, url: str, **kwargs):
        """Single transport call under rate limiting + global controller + circuit breaker.

        429 is handled by notifying both the global controller (for adaptive rate) and
        the local limiter (for per-worker timing). Workers are not blocked globally on
        429 cooldown; instead, the global rate is gradually reduced.
        """
        # Acquire permission from both the global controller and local limiter
        worker_id = f"{id(self)}-{random.randint(1000, 9999)}"
        await self._controller.acquire(worker_id)

        async with self._limiter:
            timer = Timer()
            with timer:
                response = await self._breaker.call(
                    lambda: self._transport.request(method, url, **kwargs)
                )
        self.metrics_obj.requests += 1
        self.metrics_obj.record_latency(timer.elapsed)
        if response.status_code == 429:
            self.metrics_obj.http_429 += 1
            # Notify both the global controller and local limiter
            retry_after = _parse_retry_after_header(response)
            self._controller.record_429(worker_id)
            self._limiter.record_429(retry_after=retry_after)
            cooldown = self._limiter.current_interval
            self.metrics_obj.rate_limit_events += 1
            self.metrics_obj.cooldown_seconds += cooldown
            logger.warning(
                "RATE_LIMIT 429 cooldown=%.1fs retry_after=%s",
                cooldown, retry_after,
            )
            # Note: We do NOT sleep here - the controller and limiter will
            # enforce appropriate delays on subsequent acquire() calls
        elif response.status_code == 403:
            self.metrics_obj.http_403 += 1
        else:
            # Successful request — recover rate in both controller and limiter
            self._controller.record_success(worker_id)
            self._limiter.record_success()
        return response

    async def _http_request(self, method: str, url: str, **kwargs):
        """Transport call with status/network retries.

        HTTP 429 is handled by _raw_request (adaptive cooldown), so we
        exclude it from transport-level retries to avoid double-backoff.
        """
        try:
            # Exclude 429 — handled by _raw_request's adaptive cooldown.
            non_retryable = RETRYABLE_STATUS_CODES - {429}
            return await retry_async(
                lambda: self._raw_request(method, url, **kwargs),
                max_retries=self._settings.max_retries,
                base_delay=self._settings.retry_base_delay,
                max_delay=self._settings.retry_max_delay,
                retryable_statuses=non_retryable,
                metrics=self.metrics_obj,
            )
        except CircuitOpenError:
            # Propagate as-is (carries retry_after) so the job layer can
            # classify it as a temporary circuit wait, not a permanent error.
            # (circuit_open_count is synced from the breaker in metrics())
            raise

    async def _graphql_request(
        self,
        payload: dict[str, str],
        headers: dict[str, str],
        friendly: str,
        max_attempts: int | None = None,
    ) -> dict:
        """POST a GraphQL payload, handling semantic errors:
        - HTTP 403 -> refresh session, rebuild payload, retry once.
        - GraphQL rate-limit (1675004 / 'rate limit') -> backoff, retry.
        - GraphQL session error (1357004/1357001 / 'session') -> refresh + retry once.
        """
        attempts = max_attempts or max(self._settings.max_retries, 1)
        last_error: Exception | None = None

        for attempt in range(attempts):
            response = await self._http_request("POST", GRAPHQL_URL, data=payload, headers=headers)
            if response.status_code == 429:
                # HTTP 429 already handled with adaptive cooldown in _raw_request.
                # If we still see 429 here, the cooldown wasn't long enough — retry.
                if attempt < attempts - 1:
                    delay = self._limiter.current_interval + random.uniform(1, 3)
                    logger.warning("GraphQL HTTP 429 (attempt %d) cooldown=%.1fs", attempt + 1, delay)
                    await asyncio.sleep(delay)
                    continue
                raise SourceRateLimitError("HTTP 429 exhausted", retry_after=self._limiter.current_interval)
            if response.status_code == 403:
                logger.warning("GraphQL 403 - refreshing session and retrying")
                if await self._refresh_session():
                    payload, headers = self._rebuild_payload(payload, headers)
                    continue
                raise SourceAuthError("Session refresh failed after GraphQL 403")

            data = _parse_graphql_json(response)
            error = _first_graphql_error(data)
            if error is None:
                return data

            code = error.get("code")
            message = str(error.get("message", ""))
            if code == 1675004 or "rate limit" in message.lower():
                self.metrics_obj.http_429 += 1
                delay = 5 * (2 ** attempt) + random.uniform(1, 3)
                self._limiter.record_429(retry_after=delay)
                logger.warning("RATE_LIMIT GraphQL (attempt %d) cooldown=%.1fs: %s", attempt + 1, delay, message)
                last_error = SourceRateLimitError(message, retry_after=delay)
                if attempt < attempts - 1:
                    await asyncio.sleep(delay)
                    continue
                raise last_error
            if code in (1357004, 1357001) or "session" in message.lower():
                logger.warning("GraphQL session error - refreshing session")
                if await self._refresh_session():
                    payload, headers = self._rebuild_payload(payload, headers)
                    continue
                raise SourceAuthError(f"Session error could not be recovered: {message}")

            last_error = SourceError(f"GraphQL error: {message} (code={code})")
            logger.error("Unhandled GraphQL error: %s", last_error)
            raise last_error

        raise last_error or SourceError(f"GraphQL request failed after {attempts} attempts")

    def _rebuild_payload(
        self, payload: dict[str, str], headers: dict[str, str]
    ) -> tuple[dict[str, str], dict[str, str]]:
        """Rebuild token fields in payload/headers after a session refresh."""
        lsd = self._tokens.get("lsd", "")
        payload["lsd"] = lsd
        payload["jazoest"] = _calculate_jazoest(lsd)
        for key in ("__rev", "__spin_r", "__spin_t", "__spin_b", "__hsi", "__dyn", "__csr", "fb_dtsg"):
            if key in self._tokens:
                payload[key] = self._tokens[key]
            else:
                payload.pop(key, None)
        headers["x-fb-lsd"] = lsd
        return payload, headers

    # ------------------------------------------------------------------
    # Payload / header construction
    # ------------------------------------------------------------------
    def _build_payload(
        self, doc_id: str, variables: dict, friendly_name: str
    ) -> dict[str, str]:
        self._request_counter += 1
        lsd = self._tokens.get("lsd", "")
        payload: dict[str, str] = {
            "av": "0",
            "__user": "0",
            "__a": "1",
            "__req": _encode_req_id(self._request_counter),
            "__hs": self._tokens.get("__hs", "20476.HYP:comet_plat_default_pkg.2.1...0"),
            "dpr": "1",
            "__ccg": "GOOD",
            "__rev": self._tokens.get("__rev", FALLBACK_REV),
            "__hsi": self._tokens.get("__hsi", str(int(time.time() * 1000))),
            "__comet_req": self._tokens.get("__comet_req", "94"),
            "lsd": lsd,
            "jazoest": self._tokens.get("jazoest") or _calculate_jazoest(lsd),
            "__spin_r": self._tokens.get("__spin_r", FALLBACK_REV),
            "__spin_b": self._tokens.get("__spin_b", "trunk"),
            "__spin_t": self._tokens.get("__spin_t", str(int(time.time()))),
            "__jssesw": "1",
            "fb_api_caller_class": "RelayModern",
            "fb_api_req_friendly_name": friendly_name,
            "server_timestamps": "true",
            "variables": json.dumps(variables, separators=(",", ":")),
            "doc_id": doc_id,
        }
        # Only include tokens genuinely extracted from the page HTML.
        for tok in ("__dyn", "__csr", "fb_dtsg", "__hsdp", "__hblp"):
            if tok in self._tokens:
                payload[tok] = self._tokens[tok]
        return payload

    def _graphql_headers(self, friendly: str, country: str, query: str) -> dict[str, str]:
        headers = self._fingerprint.get_graphql_headers()
        headers["x-fb-friendly-name"] = friendly
        headers["x-fb-lsd"] = self._tokens.get("lsd", "")
        if "x-asbd-id" in self._tokens:
            headers["x-asbd-id"] = self._tokens["x-asbd-id"]
        headers["referer"] = (
            f"{AD_LIBRARY_URL}?active_status=all&ad_type=all&country={country}&q={quote(query)}"
        )
        return headers


# ---------------------------------------------------------------------------
# Pure helpers (no I/O) - kept module-level for unit testing
# ---------------------------------------------------------------------------
def _normalize_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _score_best_match(
    requested_name: str,
    pages: list[PageHit],
    short_name_threshold: int = 5,
) -> tuple[PageHit, float, str]:
    """Score all candidates and return the best (hit, score, reason).

    Scoring tiers:
        1.0  — exact normalized match ("Nike" → "Nike")
        0.85–0.90 — strong containment ("Nike Running" contains "Nike")
        0.60–0.70 — partial containment or very strong token overlap
        0.40–0.55 — moderate token overlap (multi-word match)
        < 0.35 — rejected as too ambiguous

    Rules that PREVENT false positives:
    - Names shorter than ``short_name_threshold`` (default 5) MUST be an
      exact match or have the request be an exact prefix of the page name
      with very short suffix.  This blocks:
        "Veri"  → "Verizon"
        "Verve" → "VerveDrama"
    - Token overlap alone ("cow" in "Cowboys") scores ≤ 0.30, which is
      below the production threshold.
    - One-letter / two-letter names are always rejected unless exact.
    """
    target = _normalize_name(requested_name)
    best_hit: PageHit | None = None
    best_score = 0.0
    best_reason = ""

    for page in pages:
        page_norm = _normalize_name(page.page_name)
        score = 0.0
        reason = ""

        # ── Tier 1: Exact normalized match ──
        if page_norm == target:
            score = 1.0
            reason = "exact normalized match"
            return page, score, reason  # short-circuit — can't beat this

        # ── Tier 2: Request is prefix of page name ──
        #   e.g. "Nike" is a prefix of "NikeRunning" → score 0.85
        #   Only allowed when the request is long enough to be meaningful.
        if len(target) >= short_name_threshold and page_norm.startswith(target):
            extra_len = len(page_norm) - len(target)
            if extra_len <= 3:
                score = 0.85
                reason = f"request is prefix of page name (extra {extra_len} chars)"
            elif extra_len <= 6:
                score = 0.60
                reason = f"request is prefix of page name (extra {extra_len} chars, possible sub-brand)"
            else:
                score = 0.40
                reason = f"request is prefix of page name but page is much longer ({extra_len} chars)"

        # ── Tier 3: Page name is prefix of request ──
        elif len(target) >= short_name_threshold and target.startswith(page_norm):
            extra_len = len(target) - len(page_norm)
            if len(page_norm) >= 4 and extra_len <= 5:
                score = 0.75
                reason = f"page name is prefix of request (extra {extra_len} chars)"
            elif len(page_norm) >= 4:
                score = 0.50
                reason = "page name found in request but request is much longer"

        # ── Tier 4: Full containment (not just prefix) ──
        elif len(target) >= short_name_threshold and target in page_norm:
            extra_len = len(page_norm) - len(target)
            if extra_len <= 5:
                score = 0.65
                reason = f"request contained in page name (extra {extra_len} chars)"
            else:
                score = 0.40
                reason = f"request found in page name but page is much longer"

        # ── Tier 5: Token overlap ──
        else:
            # Token overlap is a WEAK signal — capped at 0.30
            target_tokens = set(re.split(r"[^a-z0-9]", requested_name.lower())) - {"", "the", "and", "co", "inc", "llc", "llp", "ltd"}
            page_tokens = set(re.split(r"[^a-z0-9]", page.page_name.lower())) - {"", "the", "and", "co", "inc", "llc", "llp", "ltd"}
            if target_tokens and page_tokens:
                overlap = target_tokens & page_tokens
                if overlap:
                    # Require ALL target tokens to be present for a meaningful match
                    all_tokens_present = target_tokens <= page_tokens
                    ratio = len(overlap) / max(len(target_tokens), len(page_tokens))
                    if all_tokens_present and ratio >= 0.8:
                        # All request words found in page — decent match
                        score = 0.55 + 0.1 * ratio  # 0.55–0.65
                        reason = f"all tokens present: {overlap} (ratio={ratio:.2f})"
                    elif ratio >= 0.5:
                        # Partial overlap — weak signal
                        score = 0.25 + 0.05 * ratio  # 0.25–0.30
                        reason = f"partial token overlap: {overlap} (ratio={ratio:.2f})"
                    else:
                        # Minimal overlap — almost certainly wrong
                        score = 0.10
                        reason = f"weak token overlap: {overlap} (ratio={ratio:.2f})"

        # ── Hard penalties ──

        # 1. Very short names (< short_name_threshold) require exact match
        #    This blocks: "Veri"→"Verizon", "Verve"→"VerveDrama"
        if len(target) < short_name_threshold and score < 1.0:
            # Allow prefix match ONLY if request is exact prefix with very short suffix
            if page_norm.startswith(target) and len(page_norm) - len(target) <= 2:
                score = min(score, 0.40)  # Still questionable but possible
                reason += "; short name prefix match (borderline)"
            else:
                score = min(score, 0.10)  # Hard cap
                reason += "; short name penalty (< {} chars, not exact)".format(short_name_threshold)

        # 2. Penalize page names that are very different in length
        if score > 0 and not page_norm.startswith(target) and not target.startswith(page_norm):
            len_ratio = len(page_norm) / max(len(target), 1)
            if len_ratio > 3.0:
                score *= 0.5  # Halve score if page name is 3x+ longer
                reason += "; page name much longer (ratio={:.1f})".format(len_ratio)

        # 3. One/two character names — reject unless exact
        if len(target) <= 2 and score < 1.0:
            score = 0.0
            reason = "one/two char name rejected (not exact)"

        if score > best_score:
            best_score = score
            best_hit = page
            best_reason = reason

    if best_hit is None:
        best_hit = pages[0]
        best_score = 0.10
        best_reason = "fallback to first typeahead result"

    return best_hit, best_score, best_reason


def _calculate_jazoest(lsd: str) -> str:
    """jazoest = 2 + sum of char codes of lsd."""
    if not lsd:
        return "2893"
    return str(2 + sum(ord(c) for c in lsd))


def _extract_tokens(html: str) -> dict[str, str]:
    tokens: dict[str, str] = {}
    lsd_patterns = [
        # ["LSD",[],{"token":"..."},...] — the trailing number before ] varies
        r'\["LSD",\[\],\{"token":"([^"]+)"\}[^\]]*\]',
        # "lsd":{"name":"lsd","value":"..."} — object format
        r'"lsd":\{"name":"lsd","value":"([^"]+)"\}',
        # "lsd":"..." — simple string format (legacy)
        r'"lsd":"([^"]+)"',
        r'name="lsd" value="([^"]+)"',
    ]
    for pattern in lsd_patterns:
        m = re.search(pattern, html)
        if m:
            tokens["lsd"] = m.group(1)
            break
    m = re.search(r'"__spin_r":(\d+)', html) or re.search(r'"server_revision":(\d+)', html)
    if m:
        tokens["__rev"] = m.group(1)
        tokens["__spin_r"] = m.group(1)
    m = re.search(r'"__spin_t":(\d+)', html)
    if m:
        tokens["__spin_t"] = m.group(1)
    m = re.search(r'"__spin_b":"([^"]+)"', html)
    if m:
        tokens["__spin_b"] = m.group(1)
    m = re.search(r'"__hsi":"(\d+)"', html) or re.search(r'"hsi":"(\d+)"', html)
    if m:
        tokens["__hsi"] = m.group(1)
    m = re.search(r'\["DTSGInitialData",\[\],\{"token":"([^"]+)"', html)
    if m:
        tokens["fb_dtsg"] = m.group(1)
    for key in ("__dyn", "__csr", "__hs", "__hsdp", "__hblp"):
        m = re.search(rf'"{key}":"([^"]+)"', html)
        if m:
            tokens[key] = m.group(1)
    m = re.search(r'"(?:v)"\s*:\s*"([a-f0-9]{4,10})"', html)
    if m:
        tokens["v"] = m.group(1)
    return tokens


def _extract_revision(html: str) -> str | None:
    m = re.search(r'"server_revision":(\d+)', html)
    return m.group(1) if m else None


def _extract_doc_ids(html: str) -> dict[str, str]:
    """Attempt dynamic doc_id extraction; normally returns {} for the
    homepage (hardcoded fallbacks are the expected path)."""
    found: dict[str, str] = {}
    for m in re.finditer(
        r'__d\("(AdLibrary\w+Query)[^"]*"[^)]*\).*?["\'](\d{10,20})["\']', html
    ):
        found[m.group(1)] = m.group(2)
    if found:
        logger.debug("Dynamically extracted doc_ids: %s", list(found))
    return found


def _encode_req_id(counter: int) -> str:
    if counter < 10:
        return str(counter)
    chars = "0123456789abcdefghijklmnopqrstuvwxyz"
    result = ""
    while counter:
        result = chars[counter % 36] + result
        counter //= 36
    return result


def _search_variables(
    *,
    query: str,
    country: str,
    page_ids: list[str],
    first: int,
    search_type: str,
    cursor: str | None,
    session_id: str,
    collation_token: str,
    v: str,
) -> dict:
    variables: dict = {
        "activeStatus": "ACTIVE",
        "adType": "ALL",
        "bylines": [],
        "collationToken": collation_token,
        "contentLanguages": [],
        "countries": [country],
        "excludedIDs": [],
        "first": first,
        "isTargetedCountry": False,
        "location": None,
        "mediaType": "ALL",
        "multiCountryFilterMode": None,
        "pageIDs": page_ids or [],
        "potentialReachInput": [],
        "publisherPlatforms": [],
        "queryString": query,
        "regions": [],
        "searchType": search_type,
        "sessionID": session_id,
        "source": None,
        "startDate": None,
        "v": v,
        "viewAllPageID": "0",
    }
    if cursor:
        variables["cursor"] = cursor
    return variables


def _parse_graphql_json(response) -> dict:
    text = response.text
    if text.startswith("for (;;);"):
        text = text[9:]
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SourceError(f"Meta returned non-JSON response: {exc}") from exc
    if not isinstance(data, dict):
        raise SourceError("Meta returned a non-object JSON response")
    return data


def _first_graphql_error(data: dict) -> dict | None:
    errors = data.get("errors")
    if isinstance(errors, list) and errors:
        return errors[0]
    return None


def _parse_retry_after_header(response) -> float | None:
    """Parse Retry-After header from an HTTP response."""
    try:
        headers = getattr(response, "headers", None)
        if not headers:
            return None
        value = headers.get("retry-after") or headers.get("Retry-After")
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_search_response(data: dict) -> tuple[list[dict], dict]:
    """Navigate to search_results_connection and pull edges + page_info."""
    results = (
        data.get("data", {}).get("ad_library_main", {}).get("search_results_connection")
        or data.get("data", {}).get("adLibraryMain", {}).get("searchResultsConnection")
        or data.get("data", {})
    )
    edges = results.get("edges") or []
    page_info = results.get("page_info") or results.get("pageInfo") or {}
    ads: list[dict] = []
    for edge in edges:
        node = edge.get("node", edge) if isinstance(edge, dict) else edge
        if not isinstance(node, dict):
            continue
        collated = node.get("collated_results") or []
        for ad_data in collated:
            if not isinstance(ad_data, dict):
                continue
            snapshot = ad_data.get("snapshot") or {}
            flattened = dict(ad_data)
            if isinstance(snapshot, dict):
                for key, value in snapshot.items():
                    flattened.setdefault(key, value)
            ads.append(flattened)
    return ads, page_info