# models/meta/async_job.py
"""
Database model for tracking async/background jobs.

Used for long-running operations like:
  - Large customer-list audience uploads (many batches)
  - Bulk campaign generation

Frontend polls GET /jobs/{id} to check status.
"""

import enum
from sqlalchemy import Column, Integer, String, Text, ForeignKey, TIMESTAMP, Enum as SAEnum
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from db.base import Base


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class JobType(str, enum.Enum):
    AUDIENCE_UPLOAD   = "AUDIENCE_UPLOAD"    # Upload customer list to Meta
    CAMPAIGN_PUBLISH  = "CAMPAIGN_PUBLISH"   # Full campaign generation
    AUDIENCE_REFRESH  = "AUDIENCE_REFRESH"   # Replace audience user list
    VIDEO_AD_GENERATION = "VIDEO_AD_GENERATION"
    VIDEO_AD_RENDER     = "VIDEO_AD_RENDER"


class JobStatus(str, enum.Enum):
    PENDING  = "PENDING"   # Queued, not started
    RUNNING  = "RUNNING"   # In progress
    SUCCESS  = "SUCCESS"   # Completed successfully
    FAILED   = "FAILED"    # Encountered a fatal error


# ---------------------------------------------------------------------------
# AsyncJob Table
# ---------------------------------------------------------------------------

class AsyncJob(Base):
    """
    Tracks background/async operations so the frontend can poll for results.

    Usage:
        1. Create a job record (PENDING) when a long operation is kicked off.
        2. Update to RUNNING when execution starts.
        3. Store result_json on SUCCESS or error_message on FAILED.
        4. Frontend calls GET /jobs/{id} to poll.
    """
    __tablename__ = "async_jobs"

    id = Column(Integer, primary_key=True, index=True)

    # --- Ownership ---
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)

    # --- Classification ---
    job_type = Column(SAEnum(JobType),   nullable=False)
    status   = Column(SAEnum(JobStatus), nullable=False, default=JobStatus.PENDING)

    # --- Context: what this job is working on ---
    # e.g., meta_audience_id for AUDIENCE_UPLOAD jobs
    related_entity_id   = Column(String(50), nullable=True)
    related_entity_type = Column(String(50), nullable=True)  # "audience", "campaign"

    # --- Progress tracking ---
    progress_current = Column(Integer, nullable=True)  # e.g., batches uploaded so far
    progress_total   = Column(Integer, nullable=True)  # e.g., total batches

    # --- Output ---
    result_json   = Column(JSONB, nullable=True)   # Full result on SUCCESS
    error_message = Column(Text, nullable=True)    # Error details on FAILED

    # --- Timestamps ---
    created_at  = Column(TIMESTAMP(timezone=True), server_default=func.now())
    started_at  = Column(TIMESTAMP(timezone=True), nullable=True)
    finished_at = Column(TIMESTAMP(timezone=True), nullable=True)

    # --- Relationships ---
    user = relationship("User")
