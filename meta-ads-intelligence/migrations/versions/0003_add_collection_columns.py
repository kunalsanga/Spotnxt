"""Add collection columns: brand resolution, campaign metrics, job tracking.

Revision ID: 0003_add_collection_columns
Revises: 0002_creative_media
Create Date: 2026-09-04

"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "0003_add_collection_columns"
down_revision = "0002_creative_media"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # --- brands ---
    op.add_column("brands", sa.Column("normalized_name", sa.String(length=255), nullable=True))
    op.add_column("brands", sa.Column("page_name", sa.String(length=255), nullable=True))
    op.add_column("brands", sa.Column("resolution_status", sa.String(length=20), nullable=True))
    op.add_column("brands", sa.Column("resolution_error", sa.String(length=1024), nullable=True))
    op.create_index("ix_brands_normalized_name", "brands", ["normalized_name"])

    # --- campaigns ---
    op.add_column("campaigns", sa.Column("total_brands", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("campaigns", sa.Column("completed_brands", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("campaigns", sa.Column("failed_brands", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("campaigns", sa.Column("total_ads", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("campaigns", sa.Column("duration_ms", sa.Integer(), nullable=True))

    # --- scrape_jobs ---
    op.add_column("scrape_jobs", sa.Column("pages_processed", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("scrape_jobs", sa.Column("requests_made", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("scrape_jobs", sa.Column("retries", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("scrape_jobs", sa.Column("new_ads", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("scrape_jobs", sa.Column("updated_ads", sa.Integer(), nullable=False, server_default="0"))

    # --- ads ---
    op.add_column("ads", sa.Column("image_url", sa.Text(), nullable=True))
    op.add_column("ads", sa.Column("video_url", sa.Text(), nullable=True))
    op.add_column("ads", sa.Column("ad_library_url", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("ads", "ad_library_url")
    op.drop_column("ads", "video_url")
    op.drop_column("ads", "image_url")
    op.drop_column("scrape_jobs", "updated_ads")
    op.drop_column("scrape_jobs", "new_ads")
    op.drop_column("scrape_jobs", "retries")
    op.drop_column("scrape_jobs", "requests_made")
    op.drop_column("scrape_jobs", "pages_processed")
    op.drop_column("campaigns", "duration_ms")
    op.drop_column("campaigns", "total_ads")
    op.drop_column("campaigns", "failed_brands")
    op.drop_column("campaigns", "completed_brands")
    op.drop_column("campaigns", "total_brands")
    op.drop_index("ix_brands_normalized_name", table_name="brands")
    op.drop_column("brands", "resolution_error")
    op.drop_column("brands", "resolution_status")
    op.drop_column("brands", "page_name")
    op.drop_column("brands", "normalized_name")
