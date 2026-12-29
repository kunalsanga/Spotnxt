# api/routes/meta/jobs.py
"""
Async Job Status API

GET /api/jobs/{job_id} — Poll status of a background job

Used by the frontend to track long-running operations like:
  - Large customer-list audience uploads
  - Bulk campaign generation
"""

import logging
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from db.session import get_async_db
from models.meta.async_job import AsyncJob

log = logging.getLogger("api.jobs")
router = APIRouter()


@router.get("/jobs/{job_id}", tags=["Jobs"])
async def get_job_status(
    job_id:  int,
    user_id: int,
    db:      AsyncSession = Depends(get_async_db),
):
    """
    Poll the status of a background/async job.

    Returns:
    ```json
    {
      "id": 42,
      "job_type": "AUDIENCE_UPLOAD",
      "status": "SUCCESS",               // PENDING | RUNNING | SUCCESS | FAILED
      "progress_current": 5,
      "progress_total": 5,
      "result_json": { ... },            // populated on SUCCESS
      "error_message": null,             // populated on FAILED
      "created_at": "2025-01-01T...",
      "finished_at": "2025-01-01T..."
    }
    ```

    Poll this endpoint every 2-5 seconds until `status` is `SUCCESS` or `FAILED`.
    """
    result = await db.execute(
        select(AsyncJob).where(
            AsyncJob.id == job_id,
            AsyncJob.user_id == user_id,
        )
    )
    job = result.scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail=f"Job id={job_id} not found.")

    return {
        "id":                  job.id,
        "job_type":            job.job_type,
        "status":              job.status,
        "related_entity_id":   job.related_entity_id,
        "related_entity_type": job.related_entity_type,
        "progress_current":    job.progress_current,
        "progress_total":      job.progress_total,
        "result_json":         job.result_json,
        "error_message":       job.error_message,
        "created_at":          job.created_at.isoformat() if job.created_at else None,
        "started_at":          job.started_at.isoformat() if job.started_at else None,
        "finished_at":         job.finished_at.isoformat() if job.finished_at else None,
    }
