"""Unit tests for media metrics aggregation (TASK 9)."""
from __future__ import annotations

from app.services.media_downloader import DownloadMetrics


class TestDownloadMetrics:
    def test_merge_accumulates_counts(self) -> None:
        a = DownloadMetrics()
        a.total = 3
        a.successful = 2
        a.failed = 1
        a.retry_count = 1
        a.total_bytes = 300
        a.latencies = [0.1, 0.2]

        b = DownloadMetrics()
        b.total = 5
        b.successful = 4
        b.failed = 1
        b.retry_count = 2
        b.total_bytes = 500
        b.latencies = [0.3]

        a.merge(b)

        assert a.total == 8
        assert a.successful == 6
        assert a.failed == 2
        assert a.retry_count == 3
        assert a.total_bytes == 800
        assert a.latencies == [0.1, 0.2, 0.3]
        assert abs(a.avg_latency() - 0.2) < 1e-9

    def test_merge_keeps_individual_fields(self) -> None:
        a = DownloadMetrics()
        a.timeout_count = 1
        a.not_found = 2
        a.forbidden = 3
        a.invalid_content = 4
        a.rate_limited = 5
        a.duplicate_url = 6
        a.duplicate_content = 7
        a.skipped = 8

        a.merge(DownloadMetrics())

        assert a.timeout_count == 1
        assert a.not_found == 2
        assert a.forbidden == 3
        assert a.invalid_content == 4
        assert a.rate_limited == 5
        assert a.duplicate_url == 6
        assert a.duplicate_content == 7
        assert a.skipped == 8

    def test_to_dict_exposes_flat_report_keys(self) -> None:
        m = DownloadMetrics()
        m.total = 10
        m.successful = 8
        m.failed = 2
        m.latencies = [0.1, 0.2, 0.3, 0.4]

        d = m.to_dict()

        assert d["media_total"] == 10
        assert d["media_successful"] == 8
        assert d["media_failed"] == 2
        assert d["media_retry_count"] == 0
        assert d["media_avg_latency_s"] == 0.25
        assert d["media_p95_latency_s"] == 0.4

    def test_to_dict_empty_latencies(self) -> None:
        d = DownloadMetrics().to_dict()
        assert d["media_avg_latency_s"] is None
        assert d["media_p95_latency_s"] is None