# Social Prospect Engine

AI-powered B2B prospect discovery across X/Twitter and Reddit. Scrapes social posts, analyzes them with Azure OpenAI, scores prospects for Spotnxt, and presents them in a React dashboard.

## Architecture

```
Search Query
  → Apify Scraper (X or Reddit)
  → Database Ingestion (dedup, normalize)
  → Azure OpenAI GPT-5-nano Analysis
  → Deterministic Scoring (0–100)
  → FastAPI API
  → React/Vite Dashboard
  → CSV Export
```

### Supported Sources

| Source | Scraper | Actor |
|--------|---------|-------|
| X/Twitter | `ApifyXScraper` | Configurable via `APIFY_ACTOR_ID` |
| Reddit | `ApifyRedditScraper` | `harshmaur/reddit-scraper` |

## Quick Start

### 1. Install Dependencies

```bash
pip install -r requirements.txt
```

### 2. Configure Environment

Copy `.env.example` to `.env` and fill in your credentials:

```env
# Apify (shared for X and Reddit)
APIFY_API_TOKEN=your_apify_token

# X/Twitter scraper
APIFY_ACTOR_ID=apify/twitter-scraper
X_LOGIN_COOKIES=auth_token=xxx;ct0=yyy

# Reddit scraper
APIFY_REDDIT_ACTOR_ID=harshmaur/reddit-scraper

# Azure OpenAI
AZURE_OPENAI_ENDPOINT_FAST=https://your-endpoint.openai.azure.com/
AZURE_OPENAI_KEY_FAST=your_key
AZURE_FAST_MODEL_DEPLOYMENT=gpt-5-nano
AZURE_API_VERSION=2025-01-01-preview
```

### 3. Run

**Start the API server:**
```bash
python main.py
```

**Start the worker (processes jobs):**
```bash
python worker.py
```

**Start the frontend:**
```bash
cd frontend && npm install && npm run dev
```

## Reddit Integration

### How It Works

Reddit posts flow through the same pipeline as X/Twitter posts:

1. **Scraping**: Apify `harshmaur/reddit-scraper` actor searches Reddit by keyword
2. **Ingestion**: Posts/comments are normalized and stored with `source="reddit"`
3. **AI Analysis**: Same Azure OpenAI pipeline analyzes Reddit content with source-aware prompts
4. **Scoring**: Same deterministic scoring framework — Reddit and X scores are directly comparable
5. **API/CSV**: Source field is included in all responses and exports

### Reddit Data Collected

- Subreddit name
- Post title and body text
- Author/username
- Post URL and permalink
- Score/upvotes
- Comment count
- Created date
- Whether it's a post or comment

### Creating a Reddit Search Job

Via the API or by adding to `worker.py`'s `REDDIT_QUERIES`:

```python
# In worker.py
REDDIT_QUERIES = ['"Meta ads" "ROAS"', '"Facebook ads" "ROAS"']
```

Or create a job directly via the database:

```python
from sqlmodel import Session
from core.database import engine
from models.prospect import SearchJob

with Session(engine) as session:
    job = SearchJob(keyword="Meta ads ROAS", source="reddit", status="PENDING")
    session.add(job)
    session.commit()
```

### Example Reddit Query

```
"Meta ads" "ROAS"
"Facebook ads" "CPA"
"creative fatigue" "ad performance"
```

### Source Filtering

```bash
# All sources
GET /api/prospects?source=all

# X/Twitter only
GET /api/prospects?source=x

# Reddit only
GET /api/prospects?source=reddit
```

### CSV Export

CSV exports include a `Source` column as the first field:

```csv
Source,Score,Username,Name,Profile URL,Followers,...
REDDIT,85,marketingguru,Marketing Guru,https://reddit.com/user/marketingguru,...
X,92,socialads,Social Ads,https://x.com/socialads,...
```

## API Reference

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/prospects` | GET | List prospects with filters |
| `/api/prospects/csv` | GET | Export prospects as CSV |
| `/` | GET | Health check |

### Query Parameters

| Param | Type | Description |
|-------|------|-------------|
| `source` | string | `x`, `reddit`, or omit for all |
| `status` | string | `analyzed`, `unanalyzed`, or `all` |
| `min_score` | int | Minimum score threshold |
| `intent_level` | string | `HIGH`, `MEDIUM`, `LOW` |
| `pain_category` | string | Filter by pain category |
| `spotnxt_fit` | string | `HIGH`, `MEDIUM`, `LOW` |
| `skip` | int | Pagination offset |
| `limit` | int | Results per page (max 100) |

## Project Structure

```
social-prospect-engine/
├── main.py                    # FastAPI entry point
├── worker.py                  # Job scheduler and processor
├── core/
│   ├── config.py              # Settings (env vars)
│   ├── database.py            # SQLite engine + session
│   ├── ingestion.py           # Post dedup and storage
│   └── workflow.py            # Job orchestration
├── models/
│   └── prospect.py            # SocialProfile, Post, ProspectAnalysis, SearchJob
├── scrapers/
│   ├── base.py                # X scraper ABC + normalized models
│   ├── reddit_base.py         # Reddit scraper ABC + normalized models
│   ├── apify_provider.py      # Apify X scraper implementation
│   └── reddit_apify.py        # Apify Reddit scraper implementation
├── ai/
│   ├── pipeline.py            # AI analysis orchestrator
│   ├── prefilter.py           # Deterministic noise filter
│   ├── prompts.py             # LLM system prompt
│   ├── schemas.py             # Pydantic models for AI output
│   └── scorer.py              # Deterministic scoring (0–100)
├── routers/
│   └── prospects.py           # FastAPI endpoints
├── tests/
│   ├── test_workflow_validation.py  # Workflow tests
│   ├── test_gtm_api.py             # API tests
│   └── test_reddit_integration.py  # Reddit-specific tests
└── frontend/                  # React/Vite dashboard
```

## Running Tests

```bash
# Run all tests
python -c "
import sys; sys.path.insert(0, '.')
from tests.test_workflow_validation import *
from tests.test_gtm_api import *
from tests.test_reddit_integration import *

test_successful_flow()
test_scraper_failure()
test_ai_failure()
test_idempotent_processing()

seed_db()
test_get_analyzed_prospects()
test_get_unanalyzed_prospects()
test_get_all_prospects()
test_filtering()
test_csv_export()

test_reddit_successful_flow()
test_reddit_source_routing()
test_reddit_scraper_failure()
test_reddit_post_normalization()
test_source_field_backward_compatibility()
test_api_source_filter()
test_csv_source_column()

print('ALL 16 TESTS PASSED')
"
```

## Configuration

All secrets are loaded from environment variables via `.env`. Never hardcode API keys.

| Variable | Required | Description |
|----------|----------|-------------|
| `APIFY_API_TOKEN` | Yes | Apify platform token |
| `APIFY_ACTOR_ID` | Yes | X/Twitter scraper actor ID |
| `APIFY_REDDIT_ACTOR_ID` | No | Reddit scraper actor (default: `harshmaur/reddit-scraper`) |
| `X_LOGIN_COOKIES` | Yes | X login cookies (`auth_token=...;ct0=...`) |
| `AZURE_OPENAI_ENDPOINT_FAST` | Yes | Azure OpenAI endpoint |
| `AZURE_OPENAI_KEY_FAST` | Yes | Azure OpenAI API key |
| `AZURE_FAST_MODEL_DEPLOYMENT` | Yes | Model deployment name |
| `AZURE_API_VERSION` | Yes | Azure API version |

## Database

Uses SQLite by default (`database.db`). The `source` column on `Post` and `SearchJob` tables defaults to `"x"` for backward compatibility with existing data.
