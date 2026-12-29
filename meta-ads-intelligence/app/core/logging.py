"""Structured logging.

Produces JSON-lines logs (one object per line) when ``LOG_JSON=true`` so
they can be shipped to log aggregators, with a human text fallback.
"""
from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone


class JsonFormatter(logging.Formatter):
    """Minimal stdlib formatter that emits JSON lines."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        extra = getattr(record, "extra_fields", None)
        if isinstance(extra, dict):
            payload.update(extra)
        return json.dumps(payload, ensure_ascii=False, default=str)


class TextFormatter(logging.Formatter):
    """Human-readable formatter that still shows structured fields."""

    def format(self, record: logging.LogRecord) -> str:
        base = super().format(record)
        extra = getattr(record, "extra_fields", None)
        if isinstance(extra, dict) and extra:
            fields = " ".join(f"{k}={v}" for k, v in sorted(extra.items()))
            return f"{base} {fields}"
        return base


def setup_logging(level: str = "INFO", json_output: bool = True) -> None:
    """Configure the root logger. Safe to call multiple times (idempotent)."""
    root = logging.getLogger()
    # Avoid stacking duplicate handlers on repeated calls.
    for handler in list(root.handlers):
        root.removeHandler(handler)

    formatter: logging.Formatter = JsonFormatter() if json_output else TextFormatter(
        "%(asctime)s %(levelname)s %(name)s - %(message)s"
    )
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)
    root.addHandler(handler)
    root.setLevel(level.upper())


def log_event(logger: logging.Logger, event: str, level: int = logging.INFO, **fields) -> None:
    """Log a structured event with extra fields.

    Example:
        log_event(logger, "scrape_page_completed",
                  job_id=123, brand_id=45, page=3, ads_found=27, duration_ms=842)
    """
    logger.log(level, event, extra={"extra_fields": fields})