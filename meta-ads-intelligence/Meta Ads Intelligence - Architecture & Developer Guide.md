# Meta Ads Intelligence - Architecture & Developer Guide

This guide is designed to help developers understand exactly what this codebase does, how it is structured, and how the different components interact.

## 1. Project Overview

The **Meta Ads Intelligence Engine** is a production-oriented data platform designed to scrape, collect, and process active ads and their metadata from the Meta (Facebook) Ad Library at scale. 

**What happens inside it:**
It bypasses heavy, slow browser-based scraping (like Playwright/Selenium). Instead, it acts as an **HTTP-first API client** that speaks directly to Meta's undocumented internal GraphQL endpoints (the same ones the official Ad Library website uses). 
- It reads lists of brands/campaigns.
- It queries Meta for those brands' ads.
- It normalizes the messy raw Meta JSON into a clean, standard format.
- It saves these ads idempotently (no duplicates) into a PostgreSQL database.
- It uses a resilient, asynchronous background job system to handle rate-limits, retries, and network errors gracefully.

## 2. Frontend vs. Backend

* **Frontend side:** **None.** This project is strictly a backend service and data pipeline. It purposely does not have a user interface, dashboard, or frontend code. It is designed to act as a standalone backend engine that populates a database that a *different* frontend application can query later.
* **Backend side:** **100% Backend.** Built in **Python 3.11+** using **FastAPI** for the API server, **SQLAlchemy (Async)** for database operations, and **Alembic** for schema migrations. It stores data in **PostgreSQL**.

## 3. Architecture Structure

The application follows a clean, modular architecture. It is built to be highly resilient against network failures and Meta's endpoint changes.

```mermaid
graph TD
    A[API Router - FastAPI] --> B[Job Queue in PostgreSQL]
    B --> C[ScrapeRunner - Asyncio]
    
    subgraph Data Access Layer
    C --> D[MetaAdsSource Interface]
    D --> E[MetaInternalSource - HTTP GraphQL]
    D --> F[MetaGraphSource - Official API]
    D --> G[FixtureSource - Tests]
    end
    
    subgraph Processing
    D --> H[Normalization Layer]
    H --> I[NormalizedAd Model]
    end
    
    subgraph Persistence Layer
    I --> J[(PostgreSQL)]
    J --> K[Ads Table - Idempotent Upsert]
    J --> L[Brands, Campaigns Tables]
    end
```

**Key Architectural Concepts:**
1. **The Job System:** Scrape jobs flow through a state machine (`PENDING` → `RUNNING` → `COMPLETED` or `RETRYING`). If a worker crashes, a "sweeper" detects stale heartbeats and requeues the job.
2. **Pluggable Sources (`app/sources/`):** The app doesn't hardcode how it talks to Meta. It uses a `MetaAdsSource` interface. Currently, it primarily uses `MetaInternalSource` (the undocumented HTTP endpoint), but it can easily swap to official Graph APIs or mock fixtures for testing.
3. **Idempotency:** You can scrape the same brand 100 times, and the database will only update existing ads (`meta_ad_id` is unique) rather than creating duplicates. 

## 4. Key Files and Directories

The source code is primarily housed in the `app/` directory. Here is what each part does:

*   `README.md`: **Start here.** It contains comprehensive, heavily detailed documentation on how to run, scale, and understand the limits of the system.
*   `app/main.py`: The FastAPI entry point. It wires up the application, configures logging, and starts the server.
*   `app/api/routes.py`: Contains the REST API endpoints (health checks, triggering campaign scrapes, viewing brands).
*   `app/sources/`: The engine room for talking to Meta.
    *   `meta_internal.py`: Contains the complex, reverse-engineered logic to talk to Meta's undocumented GraphQL API (handling cookies, `lsd` tokens, and cursor pagination).
    *   `base.py`: The abstract base class that all sources must follow.
*   `app/normalization/`: Takes the chaotic JSON returned by Meta and parses it into strict, clean Python models.
*   `app/services/`: The business logic. This includes `scrape_runner` (which handles concurrency, rate limits, and circuit breakers) and database upsert logic.
*   `app/db/` & `app/models/`: SQLAlchemy database configuration and schema definitions (Brands, Ads, Campaigns, ScrapeJobs).
*   `migrations/`: Alembic migration scripts. The database schema is strictly managed here. 
*   `scripts/benchmark.py`: A CLI tool to test the scraping pipeline at scale safely via fixtures or against the live network.

## 5. Developer Quickstart

1. Ensure PostgreSQL is running (you can use the provided `docker-compose.yml`).
2. Install dependencies: `pip install -e ".[dev]"`
3. Run migrations to setup the database schema: `alembic upgrade head`
4. Start the development server: `uvicorn app.main:app --reload`

**Where to make changes:**
- To modify *how* data is fetched from Meta: look in `app/sources/`.
- To change the shape of stored data: modify models in `app/models/` and create an Alembic migration.
- To change how jobs run: look in `app/services/scrape_runner.py`.
