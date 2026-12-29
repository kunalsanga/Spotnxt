"""FastAPI application entrypoint.

Phase 1: minimal API to exercise the scraping foundation. Tables are
created ONLY via Alembic migrations - this app never calls create_all.
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import router
from app.core.config import get_settings
from app.core.logging import setup_logging


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    setup_logging(settings.log_level, settings.log_json)
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    yield
    from app.db.session import dispose_engine

    await dispose_engine()


def create_app() -> FastAPI:
    app = FastAPI(
        title="Meta Ads Intelligence Engine",
        version="0.1.0",
        description=(
            "Phase 1: HTTP-first Meta Ad Library data access, normalization, "
            "PostgreSQL persistence, idempotent job system."
        ),
        lifespan=lifespan,
    )
    app.include_router(router)
    return app


app = create_app()


if __name__ == "__main__":  # pragma: no cover
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=False)