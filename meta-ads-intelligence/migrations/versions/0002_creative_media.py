"""Add creative_media table for Phase 3A media ingestion.

Revision ID: 0002_creative_media
Revises: 0001_initial
Create Date: 2026-09-04

"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "0002_creative_media"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "creative_media",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "ad_id",
            sa.Integer(),
            sa.ForeignKey("ads.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("media_type", sa.String(length=32), nullable=False),
        sa.Column("storage_key", sa.String(length=512), nullable=True),
        sa.Column("mime_type", sa.String(length=128), nullable=True),
        sa.Column("file_size", sa.BigInteger(), nullable=True),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("sha256", sa.String(length=64), nullable=True),
        sa.Column("phash", sa.String(length=64), nullable=True),
        sa.Column(
            "download_status",
            sa.String(length=20),
            nullable=False,
            server_default="PENDING",
        ),
        sa.Column("http_status", sa.Integer(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_unique_constraint("uq_media_ad_source", "creative_media", ["ad_id", "source_url"])
    op.create_index("ix_media_ad_id", "creative_media", ["ad_id"])
    op.create_index("ix_media_sha256", "creative_media", ["sha256"])
    op.create_index("ix_media_download_status", "creative_media", ["download_status"])


def downgrade() -> None:
    op.drop_index("ix_media_download_status", table_name="creative_media")
    op.drop_index("ix_media_sha256", table_name="creative_media")
    op.drop_index("ix_media_ad_id", table_name="creative_media")
    op.drop_constraint("uq_media_ad_source", "creative_media", type_="unique")
    op.drop_table("creative_media")
