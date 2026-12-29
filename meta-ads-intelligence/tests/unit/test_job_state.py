"""Job state machine unit tests (pure object mutations, no DB)."""
from __future__ import annotations

from app.models import JobStatus, ScrapeJob
from app.services import job_service


def _job(max_attempts: int = 3) -> ScrapeJob:
    return ScrapeJob(
        campaign_id=1,
        brand_id=1,
        status=JobStatus.RUNNING.value,
        attempts=0,
        max_attempts=max_attempts,
    )


async def test_complete_job() -> None:
    job = _job()
    await job_service.complete_job(None, job, ads_found=42, duration_ms=100)  # type: ignore[arg-type]
    assert job.status == JobStatus.COMPLETED.value
    assert job.ads_found == 42
    assert job.duration_ms == 100
    assert job.completed_at is not None
    assert job.last_error is None


async def test_fail_job_goes_to_retrying_with_backoff() -> None:
    job = _job(max_attempts=3)
    await job_service.fail_job(None, job, error="boom", backoff_base=2.0)  # type: ignore[arg-type]
    assert job.status == JobStatus.RETRYING.value
    assert job.attempts == 1
    assert job.next_retry_at is not None
    assert job.last_error == "boom"


async def test_fail_job_exhausts_attempts_goes_dead() -> None:
    job = _job(max_attempts=2)
    await job_service.fail_job(None, job, error="e1")  # type: ignore[arg-type]
    await job_service.fail_job(None, job, error="e2")  # type: ignore[arg-type]
    assert job.status == JobStatus.DEAD.value
    assert job.attempts == 2
    assert job.completed_at is not None


async def test_backoff_grows_with_attempts() -> None:
    job = _job(max_attempts=5)
    await job_service.fail_job(None, job, error="1", backoff_base=2.0)  # type: ignore[arg-type]
    first = job.next_retry_at
    await job_service.fail_job(None, job, error="2", backoff_base=2.0)  # type: ignore[arg-type]
    second = job.next_retry_at
    assert first is not None and second is not None
    assert second > first  # backoff grows with attempts


# ── TASK 7: failure classification ───────────────────────────────────


async def test_rate_limit_failure_goes_retry_wait() -> None:
    job = _job(max_attempts=5)
    await job_service.fail_job(  # type: ignore[arg-type]
        None, job, error="429", failure_kind="rate_limit", retry_after=10.0,
        rate_limit_base=5.0, rate_limit_max=60.0,
    )
    assert job.status == JobStatus.RETRY_WAIT.value
    assert job.attempts == 1
    assert job.next_retry_at is not None
    assert job.completed_at is None  # not terminal


async def test_rate_limit_honors_retry_after() -> None:
    job = _job(max_attempts=5)
    await job_service.fail_job(  # type: ignore[arg-type]
        None, job, error="429", failure_kind="rate_limit", retry_after=7.0,
        rate_limit_base=5.0, rate_limit_max=60.0,
    )
    delay = (job.next_retry_at - job_service.now_utc()).total_seconds()
    assert 7.0 <= delay <= 60.0


async def test_rate_limit_exhausted_becomes_failed_permanent() -> None:
    job = _job(max_attempts=2)
    await job_service.fail_job(  # type: ignore[arg-type]
        None, job, error="429", failure_kind="rate_limit"
    )
    await job_service.fail_job(  # type: ignore[arg-type]
        None, job, error="429", failure_kind="rate_limit"
    )
    assert job.status == JobStatus.FAILED_PERMANENT.value
    assert job.completed_at is not None


async def test_permanent_failure_goes_failed_permanent_immediately() -> None:
    job = _job(max_attempts=5)
    await job_service.fail_job(  # type: ignore[arg-type]
        None, job, error="resolution REJECTED", failure_kind="permanent"
    )
    assert job.status == JobStatus.FAILED_PERMANENT.value
    assert job.attempts == 1
    assert job.next_retry_at is None


async def test_cancel_job_transitions_pending(monkeypatch) -> None:
    executed: list = []

    class FakeResult:
        rowcount = 1

    class FakeSession:
        async def execute(self, stmt):
            executed.append(stmt)
            return FakeResult()

    await job_service.cancel_job(FakeSession(), job_id=7)
    assert len(executed) == 1


async def test_cancel_campaign_jobs_counts(monkeypatch) -> None:
    class FakeResult:
        rowcount = 3

    class FakeSession:
        async def execute(self, stmt):
            return FakeResult()

    n = await job_service.cancel_campaign_jobs(FakeSession(), campaign_id=2)
    assert n == 3


async def test_requeue_due_jobs(monkeypatch) -> None:
    class FakeResult:
        rowcount = 4

    class FakeSession:
        async def execute(self, stmt):
            return FakeResult()

    n = await job_service.requeue_due_jobs(FakeSession())
    assert n == 4


async def test_sweep_stale_jobs(monkeypatch) -> None:
    class FakeResult:
        rowcount = 2

    class FakeSession:
        async def execute(self, stmt):
            return FakeResult()

    n = await job_service.sweep_stale_jobs(FakeSession(), stale_seconds=60)
    assert n == 2