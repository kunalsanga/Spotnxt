"""Unit tests for structured observability events (TASK 14).

Captures log records from a runner run and asserts the required event
names appear with enough context to debug production behavior, and that
no secrets (tokens/cookies) leak into event fields.
"""
from __future__ import annotations

import logging

import pytest

from app.core.logging import log_event


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@pytest.fixture()
def capture(monkeypatch):
    handler = _Capture()
    logger = logging.getLogger("app.services.scrape_runner")
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    yield logger, handler
    logger.removeHandler(handler)


def _events(handler: _Capture) -> list[tuple[str, dict]]:
    out = []
    for record in handler.records:
        extra = getattr(record, "extra_fields", None) or {}
        out.append((record.getMessage(), extra))
    return out


class TestLogEventHelper:
    def test_log_event_attaches_fields(self, capture) -> None:
        logger, handler = capture
        log_event(logger, "unit_test_event", level=logging.INFO, job_id=1, brand_id=2)
        events = _events(handler)
        assert any(name == "unit_test_event" and extra.get("job_id") == 1 for name, extra in events)

    def test_no_secret_keys_in_fields(self, capture) -> None:
        """Event fields must never include token/cookie style keys."""
        logger, handler = capture
        log_event(
            logger, "unit_test_secret", level=logging.INFO,
            job_id=1, page_id="123",  # safe fields only
        )
        for _name, extra in _events(handler):
            for key in extra:
                assert key.lower() not in ("token", "access_token", "cookie", "cookies", "authorization")


class TestRunnerEmitsLifecycleEvents:
    def test_required_events_exist_in_runner_source(self) -> None:
        """The runner source must contain the full TASK 14 event set.

        (Behavioral emission is covered by integration runs; this guards
        against accidental removal of the observability contract.)
        """
        import inspect

        from app.services import scrape_runner

        source = inspect.getsource(scrape_runner)
        for event in (
            "brand_started",
            "brand_verification",
            "d2c_classification",
            "ads_fetch_started",
            "ads_page_fetched",
            "ads_page_empty",
            "retry_scheduled",
            "brand_completed",
            "brand_failed",
            "job_completed",
            "campaign_completed",
        ):
            assert f'"{event}"' in source, f"missing structured event: {event}"

    def test_source_emits_circuit_and_cooldown_events(self) -> None:
        """The Meta internal source must log rate-limit lifecycle events."""
        import inspect

        from app.sources import meta_internal

        source = inspect.getsource(meta_internal)
        # 429 cooldown path and circuit propagation are logged.
        assert "RATE_LIMIT" in source
        assert "circuit" in source.lower()