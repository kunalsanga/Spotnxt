# Meta Ads Intelligence Engine — Phase 1

**HTTP-first Meta Ad Library data access, normalization, PostgreSQL
persistence, and an idempotent/resumable job system.** This phase proves
the scraping foundation before any AI, media, or dashboard work begins.

> ⚠️ **This is a separate project.** It is deliberately NOT integrated
> with the Social Prospect Engine, its database, or its frontend.

---

## 1. What this project is

A production-oriented data platform that collects **active Meta
advertiser ads** and their metadata at scale (target: 1,000+ brands,
8,000+ ads), stores them idempotently in PostgreSQL, and exposes a
minimal API + benchmark harness to prove the pipeline.

**Phase 1 scope (done here):**

- Data access abstraction (`MetaAdsSource`) with pluggable sources
- Primary source: the undocumented Meta Ad Library **internal HTTP/GraphQL
  endpoint** (no browser, no Playwright)
- Secondary source scaffold: official **Graph API** (`ads_archive`)
- Deterministic **fixture source** for offline tests/benchmarks
- Normalization layer (raw Meta shape → stable `NormalizedAd` model)
- PostgreSQL models: `brands`, `ads`, `campaigns`, `scrape_jobs`
  (+ Alembic migrations, never `create_all` at startup)
- Idempotent ad persistence (`meta_ad_id UNIQUE`, upsert)
- Async, **bounded-concurrency** scrape runner with:
  - exponential backoff + jitter, `Retry-After` support
  - source-level rate limiter
  - circuit breaker
  - per-job timeout + heartbeat (crash recovery)
  - partial-failure safety (pages 1..N-1 stay persisted)
  - job state machine: PENDING → RUNNING → COMPLETED / RETRYING → … → DEAD
- Structured JSON logging
- FastAPI app with minimal endpoints (health, campaigns, brands, run)
- Benchmark harness: `--dry-run`, `--fixture`, and controlled live mode
- Test suite: unit (mocked HTTP) + integration (real PostgreSQL)

**Not in Phase 1:** AI analysis, media downloads, clustering, dashboards,
Redis, Celery, Kubernetes, browser scraping.

---

## 2. Why HTTP-first (why no Playwright)

The old prototype launched a Chromium browser per scrape and parsed DOM
selectors. That is expensive, slow, and brittle — Meta changes its DOM
frequently and each browser instance costs real CPU/RAM.

Phase 1's hierarchy:

```
1. Structured API / data source      <- official Graph API where applicable
2. HTTP/JSON requests                <- internal GraphQL endpoint (PRIMARY)
3. Managed data source               <- future (Apify, etc.)
4. Browser fallback                  <- future, LAST RESORT only
```

The primary source speaks HTTP/JSON to the same GraphQL endpoint the
`facebook.com/ads/library` website uses. A full run needs **zero browser
processes**.

---

## 3. Architecture

```
                    +----------------------+
                    |   Campaign (brands)  |
                    +----------+-----------+
                               |
                               v
              +----------------+----------------+
              |        PostgreSQL queue         |
              |   scrape_jobs (PENDING/RUNNING) |
              +----------------+----------------+
                               |
              +----------------+----------------+
              |      ScrapeRunner (asyncio)     |
              |  bounded concurrency, retries,  |
              |  rate limit, circuit breaker,   |
              |  heartbeat, timeout             |
              +----------------+----------------+
                               |
              +----------------v----------------+
              |           DataSource            |
              |  MetaAdsSource interface        |
              |   + MetaInternalSource (HTTP)   |
              |   + MetaGraphSource   (official)|
              |   + FixtureSource    (tests)    |
              +----------------+----------------+
                               |
                               v
              +----------------+----------------+
              |        Normalization layer      |
              |   raw Meta shape -> NormalizedAd|
              +----------------+----------------+
                               |
                               v
              +----------------+----------------+
              |      PostgreSQL (idempotent)    |
              |   ads (meta_ad_id UNIQUE),      |
              |   brands, campaigns, jobs       |
              +----------------+----------------+
```

Sources are swappable behind `MetaAdsSource`; the rest of the app only
ever sees `NormalizedAd`. If Meta changes its raw response, only the
adapter + normalizer change.

---

## 4. Data sources & their limitations

### 4.1 Meta internal endpoint (`meta_internal`) — PRIMARY

How it works (all reverse-engineered detail is isolated in
`app/sources/meta_internal.py`):

1. **Session bootstrap:** a plain GET of `facebook.com` (logged out)
   yields an `lsd` token, revision numbers, and cookies. The Ad Library
   page itself 403s non-browser clients, so the homepage is used. A
   genuine `lsd` is mandatory — a fabricated one is rejected.
2. **Requests:** POST form-encoded to `facebook.com/api/graphql/` with a
   `doc_id` (AdLibrarySearchPaginationQuery / typeahead query) and a
   `variables` JSON blob.
3. **Pagination:** cursor-based (`page_info.has_next_page/end_cursor`).
4. **Response:** `for (;;);`-prefixed JSON; errors under `errors[]`.
   Rate-limit = code `1675004`; session expiry = `1357004/1357001`.

**Risks (documented, not hidden):**

- The endpoint is **undocumented** and can change at any time.
- Meta may throttle or block datacenter IPs; CAPTCHAs are possible.
- No login/account is used — the logged-out flow only.
- This project implements **no CAPTCHA bypass** and **no access-control
  evasion**.

### 4.2 Official Graph API (`meta_graph`) — enrichment only

Per Meta's docs (Graph API v26.0), the official `ads_archive` API only
returns **commercial ads that reached the EU**, plus political/issue ads
globally. It is therefore **not** a global commercial-ad source and is
implemented as an isolated adapter for EU/political enrichment. It
requires `META_ACCESS_TOKEN`.

### 4.3 Fixture source (`fixture`) — tests & benchmarks

Deterministic synthetic data shaped exactly like the internal endpoint's
"live flat" responses, through the **full pipeline** (no network).

### 4.4 Future tiers

`ApifySource` and `BrowserSource` plug into the same interface. Not
implemented in Phase 1.

---

## 5. Database

PostgreSQL, schema managed exclusively by Alembic
(`migrations/versions/0001_initial.py`).

| Table | Key columns | Uniqueness / indexes |
| --- | --- | --- |
| `brands` | name, page_id, page_url, country, status, ads_found, last_scraped_at, attempt_count, last_error | `page_id` UNIQUE; `status`; `last_scraped_at` |
| `ads` | meta_ad_id, brand_id, campaign_id, status, started_date, ended_date, primary_text, headline, description, cta, landing_url, landing_domain, platforms[], languages[], country, spend/impressions ranges, currency, raw_json | **`meta_ad_id` UNIQUE** (idempotency anchor); `brand_id`; `campaign_id`; `started_date`; `landing_domain` |
| `campaigns` | name, country, status, budget_usd, started_at, completed_at, stats | — |
| `scrape_jobs` | campaign_id, brand_id, status, attempts, max_attempts, priority, next_retry_at, last_error, ads_found, duration_ms, heartbeat_at | `(status, next_retry_at)` for claiming; **`(brand_id, campaign_id)` UNIQUE** (one job per brand per campaign) |

**Idempotency:** running a brand twice never duplicates ads — upsert on
`meta_ad_id` updates content and `last_seen_at` while preserving
`first_seen_at` and the original owning brand.

---

## 6. Job system

Job lifecycle:

```
PENDING -> RUNNING -> COMPLETED
              |-> RETRYING --(backoff window passes)--> PENDING
              |-> DEAD   (attempts exhausted - dead letter)
              |-> CANCELLED
```

- Workers claim jobs atomically (`SELECT ... FOR UPDATE SKIP LOCKED`).
- A failure at brand 735 **never** re-runs brands 1–734: page batches are
  committed as they arrive, and completed jobs stay COMPLETED.
- Crashed workers are recovered by the **sweeper**: RUNNING jobs with a
  stale `heartbeat_at` are requeued as PENDING.
- `next_retry_at` gates RETRYING jobs; `requeue_due_jobs` releases them
  when their backoff window passes.

---

## 7. Project layout

```
meta-ads-intelligence/
├── app/
│   ├── api/            # FastAPI routes (health, campaigns, brands)
│   ├── core/           # config, logging, retry, rate limiter, circuit breaker
│   ├── db/             # engine/session (migrations are the only schema source)
│   ├── models/         # Brand, Ad, Campaign, ScrapeJob, enums
│   ├── schemas/        # Pydantic request/response models
│   ├── services/       # job_service, ads upsert, scrape_runner, campaign_service
│   ├── sources/        # base interface, transports, meta_internal, meta_graph, fixture
│   ├── normalization/  # NormalizedAd + raw->normalized parsers
│   └── main.py         # FastAPI app
├── migrations/         # Alembic (env.py, versions/)
├── scripts/
│   └── benchmark.py    # 10/100/500/1000-brand benchmark harness
├── tests/
│   ├── fixtures/       # realistic raw Meta response builders
│   ├── unit/           # mocked-HTTP tests (no DB, no network)
│   └── integration/    # PostgreSQL-backed tests
├── docker-compose.yml  # PostgreSQL for local dev
├── Dockerfile
├── pyproject.toml
└── .env.example
```

---

## 8. Installation & setup

Prerequisites: Python 3.11+, Docker (for PostgreSQL), `make` optional.

```bash
git init   # already done if cloned fresh
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"          # + ".[tls]" for curl_cffi transport
cp .env.example .env             # edit as needed (never commit .env)
```

Start PostgreSQL and apply migrations:

```bash
docker compose up -d db
alembic upgrade head
```

Run the API:

```bash
uvicorn app.main:app --reload
curl http://localhost:8000/health
```

---

## 9. Environment variables

See `.env.example` for the full list. Key ones:

| Variable | Default | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | `postgresql+asyncpg://…/meta_ads_intelligence` | async SQLAlchemy URL |
| `META_ACCESS_TOKEN` | *(empty)* | official Graph API token (enrichment only) |
| `META_INTERNAL_TRANSPORT` | `httpx` | `httpx` or `curl_cffi` (Chrome TLS impersonation) |
| `META_INTERNAL_PROXY` | *(empty)* | optional proxy for the internal source |
| `MAX_CONCURRENCY` | `4` | bounded async brand concurrency |
| `REQUESTS_PER_SECOND` | `1.0` | internal-source rate limit |
| `MAX_RETRIES` | `3` | transport retry attempts |
| `JOB_MAX_ATTEMPTS` | `3` | job attempts before DEAD |
| `JOB_TIMEOUT` | `600` | hard per-job timeout (s) |
| `JOB_STALE_SECONDS` | `300` | heartbeat staleness for crash recovery |
| `COUNTRY` | `US` | default ISO country code |
| `META_SOURCE` | `internal` | default source: `internal`/`graph`/`fixture` |

**Never commit secrets.** `.env` is git-ignored; production should inject
these from a secret manager.

---

## 10. Running tests

```bash
# Unit tests - no database, no network, mocked HTTP only
pytest tests/unit -v

# Integration tests - require PostgreSQL (auto-created test DB)
pytest tests/integration -v

# Everything
pytest -v
```

Integration tests connect to `TEST_DATABASE_URL` (default
`postgresql+asyncpg://postgres:postgres@localhost:5432/meta_ads_intelligence_test`),
create it if missing, apply migrations, and truncate between tests. If
PostgreSQL is unreachable they are **skipped**, not failed.

Covered: normalization (all formats + malformed input), pagination,
empty results, duplicate/upsert idempotency, DB constraints, retries
(429/500/timeout), GraphQL rate-limit & session errors, partial
pagination failure, job state transitions, crash recovery (stale
heartbeat sweep), cancellation.

---

## 11. Benchmark harness

```bash
# Plan only - touches nothing
python scripts/benchmark.py --dry-run --brands 1000

# Safe: full pipeline on deterministic fixture data (no network)
python scripts/benchmark.py --brands 10   --fixture
python scripts/benchmark.py --brands 100  --fixture
python scripts/benchmark.py --brands 500  --fixture
python scripts/benchmark.py --brands 1000 --fixture

# LIVE (network): REQUIRES an explicit brand list.
#   File format: one brand per line: "Name" or "Name,page_id"
python scripts/benchmark.py --brands 10 --brands-file brands.txt
```

Report includes: runtime, throughput (brands/min), success rate, ads
collected/inserted/updated, requests + rate, avg/p95 latency, retries,
429/403 counts, other errors, DB write time, peak RAM, avg CPU.
Resource metrics are **process-level psutil samples** (approximate under
containers/CI) and labelled as such.

**Safety rules:**

- `--fixture` is the default way to benchmark; it performs **zero**
  external requests.
- Live mode refuses to run without `--brands-file` (no guessing).
- Live mode without a real scrape plan will hit Meta — start small
  (1–10 brands), respect `REQUESTS_PER_SECOND`, and never run a 1,000-brand
  live scrape uncontrolled.

---

## 12. Scaling strategy

- Phase 1 uses one in-process runner with bounded concurrency
  (`MAX_CONCURRENCY`). Increasing concurrency is a config change.
- The job queue lives in PostgreSQL, so **multiple runner processes**
  (or hosts) can claim jobs safely via `SKIP LOCKED` — this is the
  natural path from 1,000 → 5,000 brands without an architecture change.
- Ads are upserted by `meta_ad_id`; re-runs cost only UPDATEs.
- Media URLs are stored but **media is never downloaded in Phase 1** —
  bandwidth/storage stay near zero until the media pipeline exists.

---

## 13. Known risks

1. **Undocumented endpoint.** The internal GraphQL endpoint and its
   `doc_id`s can change at any time. All such detail is isolated in
   `app/sources/meta_internal.py` + the normalizer, so a fix touches one
   module — but a Meta frontend change can still break a run until the
   adapter is updated.
2. **Blocking/CAPTCHA.** Meta may rate-limit or block non-browser
   clients, especially from datacenter IPs. Proxies (`META_INTERNAL_PROXY`)
   and the `curl_cffi` transport are mitigation options; the fixture
   source keeps tests/CI independent of this.
3. **Coverage limits of the official API.** `ads_archive` does not return
   global commercial ads — it cannot replace the internal source.
4. **Legal/compliance.** Meta's Platform Terms restrict unauthorized
   automated collection. This project does not bypass CAPTCHAs, does not
   use login credentials, and does not evade access controls. **A legal
   review is required before production launch** — this README is not
   legal advice.

---

## 14. What's deliberately NOT here yet

AI analysis, creative clustering, media downloads/storage, dashboards,
Redis/Celery/Kubernetes, browser scraping, competitor intelligence, and
client recommendations. Those are later phases on top of this foundation.

---

## 15. License

Proprietary (SpotNXT). See `pyproject.toml`.