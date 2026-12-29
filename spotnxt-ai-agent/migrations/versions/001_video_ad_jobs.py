"""add_video_ad_jobs_table

Revision ID: 001_video_ad_jobs
Revises: (set this to the latest existing revision ID in your project)
Create Date: 2026-05-18

Creates the ``video_ad_jobs`` table that stores the full lifecycle state of
each AI video-ad generation workflow.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# ── Revision identifiers ─────────────────────────────────────────────────────
revision = "001_video_ad_jobs"
down_revision = None   # ← set to the current head revision in your project
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "video_ad_jobs",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            nullable=False,
        ),
        # ── Status ──────────────────────────────────────────────────────────
        sa.Column("status", sa.String(50), nullable=False, server_default="PENDING"),
        sa.Column("error_message", sa.Text, nullable=True),
        # ── Request payload ─────────────────────────────────────────────────
        sa.Column("request_payload", postgresql.JSONB, nullable=True),
        # ── Agent / engine outputs ───────────────────────────────────────────
        sa.Column("creative_brief", sa.Text, nullable=True),
        sa.Column("script", sa.Text, nullable=True),
        sa.Column("storyboard", postgresql.JSONB, nullable=True),
        sa.Column("avatar_profiles", postgresql.JSONB, nullable=True),
        sa.Column("camera_plan", postgresql.JSONB, nullable=True),
        sa.Column("keyframe_urls", postgresql.JSONB, nullable=True),
        sa.Column("clip_urls", postgresql.JSONB, nullable=True),
        sa.Column("audio_url", sa.String(1024), nullable=True),
        sa.Column("final_video_url", sa.String(1024), nullable=True),
        # ── Timestamps ──────────────────────────────────────────────────────
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    # Index on status for fast queue-style queries
    op.create_index("ix_video_ad_jobs_status", "video_ad_jobs", ["status"])


def downgrade() -> None:
    op.drop_index("ix_video_ad_jobs_status", table_name="video_ad_jobs")
    op.drop_table("video_ad_jobs")
