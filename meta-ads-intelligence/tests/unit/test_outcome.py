"""Unit tests for brand outcome classification (TASK 10).

A resolved brand returning zero ads is NOT a failure.  These tests lock
the fact-driven mapping from job state + failure kind + verification
status to the outcome label stored on ``brands.outcome``.
"""
from __future__ import annotations

import pytest

from app.services.outcome import Outcome, classify_outcome


class TestCompletedJobs:
    def test_completed_with_ads_is_collected(self) -> None:
        assert classify_outcome(job_status="COMPLETED", ads_found=12) is Outcome.COLLECTED

    def test_completed_zero_ads_verified_page_is_zero_ads(self) -> None:
        """Zero ads on a verified page is legitimate - NOT a failure."""
        assert classify_outcome(
            job_status="COMPLETED",
            ads_found=0,
            verification_status="CONFIRMED",
        ) is Outcome.ZERO_ADS

    def test_completed_zero_ads_review_page_is_zero_ads(self) -> None:
        assert classify_outcome(
            job_status="COMPLETED",
            ads_found=0,
            verification_status="REVIEW",
        ) is Outcome.ZERO_ADS

    def test_completed_zero_ads_rejected_page_is_wrong_page(self) -> None:
        assert classify_outcome(
            job_status="COMPLETED",
            ads_found=0,
            verification_status="REJECTED",
        ) is Outcome.WRONG_PAGE

    @pytest.mark.parametrize(
        "d2c", ["B2B", "ENTERPRISE", "MEDIA", "NONPROFIT", "MARKETPLACE", "OTHER"]
    )
    def test_completed_zero_ads_non_consumer_is_d2c_rejected(self, d2c: str) -> None:
        assert classify_outcome(
            job_status="COMPLETED",
            ads_found=0,
            verification_status="CONFIRMED",
            d2c_status=d2c,
        ) is Outcome.D2C_REJECTED

    @pytest.mark.parametrize("d2c", ["D2C", "CONSUMER_BRAND", "RETAILER", "UNKNOWN", None])
    def test_completed_zero_ads_consumer_or_unknown_is_zero_ads(self, d2c) -> None:
        assert classify_outcome(
            job_status="COMPLETED",
            ads_found=0,
            verification_status="CONFIRMED",
            d2c_status=d2c,
        ) is Outcome.ZERO_ADS


class TestFailedJobs:
    def test_rate_limit_failure_is_rate_limited(self) -> None:
        assert classify_outcome(
            job_status="RETRY_WAIT",
            failure_kind="rate_limit",
            error_message="HTTP 429 exhausted",
        ) is Outcome.RATE_LIMITED

    def test_dead_from_rate_limit_is_rate_limited(self) -> None:
        """Even an exhausted rate-limit job stays RATE_LIMITED - it was
        throttling, not a data problem."""
        assert classify_outcome(
            job_status="DEAD",
            failure_kind="rate_limit",
        ) is Outcome.RATE_LIMITED

    def test_permanent_not_found(self) -> None:
        assert classify_outcome(
            job_status="FAILED_PERMANENT",
            failure_kind="permanent",
            error_message="Could not resolve brand 'Xyz Qwerty' in US via typeahead",
        ) is Outcome.NOT_FOUND

    def test_permanent_rejection_is_wrong_page(self) -> None:
        assert classify_outcome(
            job_status="FAILED_PERMANENT",
            failure_kind="permanent",
            error_message="Brand 'Columbia' verification REJECTED: best candidate "
            "'Columbia Gas' scored 0.31 (review threshold 0.50).",
        ) is Outcome.WRONG_PAGE

    def test_permanent_resolution_error(self) -> None:
        assert classify_outcome(
            job_status="FAILED_PERMANENT",
            failure_kind="permanent",
            error_message="Resolution failed unexpectedly",
        ) is Outcome.RESOLUTION_FAILED

    def test_permanent_generic_is_permanent_error(self) -> None:
        assert classify_outcome(
            job_status="FAILED_PERMANENT",
            failure_kind="permanent",
            error_message="TypeError: 'NoneType' object is not subscriptable",
        ) is Outcome.PERMANENT_ERROR

    def test_transient_is_temporary_error(self) -> None:
        assert classify_outcome(
            job_status="RETRYING",
            failure_kind="transient",
            error_message="ConnectTimeout",
        ) is Outcome.TEMPORARY_ERROR

    def test_transient_resolution_error_is_resolution_failed(self) -> None:
        assert classify_outcome(
            job_status="RETRYING",
            failure_kind="transient",
            error_message="typeahead returned non-JSON",
        ) is Outcome.RESOLUTION_FAILED


class TestDefaults:
    def test_unknown_state_defaults_temporary(self) -> None:
        assert classify_outcome(job_status=None) is Outcome.TEMPORARY_ERROR

    def test_retry_wait_without_kind_defaults_temporary(self) -> None:
        assert classify_outcome(job_status="RETRY_WAIT") is Outcome.TEMPORARY_ERROR

    def test_outcome_values_are_stable_strings(self) -> None:
        """Labels are persisted to the DB; their string values must never change."""
        expected = {
            "ZERO_ADS", "NOT_FOUND", "WRONG_PAGE", "D2C_REJECTED",
            "RATE_LIMITED", "TEMPORARY_ERROR", "PERMANENT_ERROR",
            "RESOLUTION_FAILED", "COLLECTED",
        }
        assert {o.value for o in Outcome} == expected