"""Brand collection outcome classification (TASK 10).

A brand that returns zero ads is NOT automatically a failure.  This module
maps the observable facts of a brand attempt to a single, transparent
outcome label stored on ``brands.outcome``:

- ``ZERO_ADS``         - page resolved + verified, Meta legitimately returned 0 ads.
- ``NOT_FOUND``        - typeahead returned no candidate pages at all.
- ``WRONG_PAGE``       - multi-signal verification REJECTED the best candidate
  (or D2C gating explicitly blocked collection as an unrelated entity).
- ``D2C_REJECTED``     - verification passed but the D2C/consumer-brand layer
  confidently classified the page as non-consumer.
- ``RATE_LIMITED``     - throttling (429 / open circuit) prevented completion.
- ``TEMPORARY_ERROR``  - transient transport/source error; retry may succeed.
- ``PERMANENT_ERROR``  - non-retryable error (auth, contract bugs, timeouts
  after exhaustion).
- ``RESOLUTION_FAILED``- resolution errored without fitting a narrower label.

Classification is fact-driven: callers pass what happened (job status,
failure kind, ad count, verification status, D2C status) and the function
derives the label.  Nothing is inferred about Meta data we do not have.
"""
from __future__ import annotations

import enum


class Outcome(str, enum.Enum):
    ZERO_ADS = "ZERO_ADS"
    NOT_FOUND = "NOT_FOUND"
    WRONG_PAGE = "WRONG_PAGE"
    D2C_REJECTED = "D2C_REJECTED"
    RATE_LIMITED = "RATE_LIMITED"
    TEMPORARY_ERROR = "TEMPORARY_ERROR"
    PERMANENT_ERROR = "PERMANENT_ERROR"
    RESOLUTION_FAILED = "RESOLUTION_FAILED"
    COLLECTED = "COLLECTED"


def classify_outcome(
    *,
    job_status: str | None,
    ads_found: int = 0,
    failure_kind: str | None = None,
    verification_status: str | None = None,
    d2c_status: str | None = None,
    error_message: str | None = None,
) -> Outcome:
    """Derive the outcome label from observable facts of a brand attempt.

    Parameters map to what the runner already knows:

    - ``job_status``: final ScrapeJob.status value (COMPLETED,
      FAILED_PERMANENT, RETRY_WAIT, RETRYING, DEAD, ...).
    - ``ads_found``: number of ads the job collected.
    - ``failure_kind``: runner's failure classification
      (``rate_limit`` / ``transient`` / ``permanent``) or None.
    - ``verification_status``: stored brand_verification_status
      (CONFIRMED / REVIEW / REJECTED).
    - ``d2c_status``: stored d2c_status value.
    - ``error_message``: job last_error, used only to disambiguate
      resolution failures.
    """
    status = (job_status or "").upper()
    error = (error_message or "").lower()

    # ── Completed jobs ────────────────────────────────────────────────
    if status == "COMPLETED":
        if ads_found > 0:
            return Outcome.COLLECTED
        # Zero ads on a completed job is a legitimate result - but only
        # when the page was actually verified as the intended brand.
        if verification_status == "REJECTED":
            return Outcome.WRONG_PAGE
        if (d2c_status or "").upper() in ("B2B", "ENTERPRISE", "MEDIA", "NONPROFIT", "MARKETPLACE", "OTHER"):
            return Outcome.D2C_REJECTED
        return Outcome.ZERO_ADS

    # ── Failed jobs ───────────────────────────────────────────────────
    if failure_kind == "rate_limit":
        return Outcome.RATE_LIMITED
    if failure_kind == "transient":
        # A transient failure during resolution is its own label.
        if _is_resolution_error(error):
            return Outcome.RESOLUTION_FAILED
        return Outcome.TEMPORARY_ERROR
    if failure_kind == "permanent":
        if _is_not_found_error(error):
            return Outcome.NOT_FOUND
        if _is_rejection_error(error):
            return Outcome.WRONG_PAGE
        if _is_resolution_error(error):
            return Outcome.RESOLUTION_FAILED
        return Outcome.PERMANENT_ERROR

    # Retryable-but-unresolved states keep the failure-kind label if we
    # have one (job died while still retrying rate limits, etc.).
    if status in ("RETRY_WAIT", "RETRYING") and failure_kind == "rate_limit":
        return Outcome.RATE_LIMITED
    if status == "DEAD" and failure_kind == "rate_limit":
        return Outcome.RATE_LIMITED

    return Outcome.TEMPORARY_ERROR


def _is_not_found_error(error: str) -> bool:
    return "could not resolve" in error and "typeahead" in error


def _is_rejection_error(error: str) -> bool:
    return "verification rejected" in error


def _is_resolution_error(error: str) -> bool:
    return (
        "resolve" in error
        or "typeahead" in error
        or "resolution" in error
    )
