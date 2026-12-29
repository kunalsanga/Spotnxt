import uuid
from sqlalchemy import Column, String, JSON, DateTime, Text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.sql import func
from db.base import Base


class VideoAdJob(Base):
    """Tracks the lifecycle of a single video‑ad generation workflow.

    Each row represents one end‑to‑end run from brief → final video.
    Intermediate agent outputs are stored as JSON blobs so we can inspect
    or resume from any stage without re‑running earlier steps.
    """

    __tablename__ = "video_ad_jobs"

    # Primary key: matches the workflow_id returned by the orchestrator
    id = Column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    # ── Status ─────────────────────────────────────────────────────────
    # PENDING → RUNNING → COMPLETED | FAILED
    status = Column(String(50), nullable=False, default="PENDING", index=True)
    error_message = Column(Text, nullable=True)

    # ── Request payload ─────────────────────────────────────────────────
    request_payload = Column(JSON, nullable=True)

    # ── Agent outputs (one JSON column per major stage) ─────────────────
    creative_brief = Column(Text, nullable=True)
    script = Column(Text, nullable=True)
    storyboard = Column(JSON, nullable=True)        # list of scene dicts
    avatar_profiles = Column(JSON, nullable=True)   # list of avatar dicts
    camera_plan = Column(JSON, nullable=True)       # cinematography metadata
    keyframe_urls = Column(JSON, nullable=True)     # GCS URLs for generated images
    clip_urls = Column(JSON, nullable=True)         # GCS URLs for motion clips
    audio_url = Column(String(1024), nullable=True)
    review_result = Column(JSON, nullable=True)   # {approved, score, issues}
    final_video_url = Column(String(1024), nullable=True)

    # ── Timestamps ──────────────────────────────────────────────────────
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
