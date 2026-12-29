"""Add brand verification, D2C qualification and outcome columns.

Revision ID: 0007_brand_verification_d2c
Revises: 0006_merge_heads
Create Date: 2026-09-08
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0007_brand_verification_d2c"
down_revision = "0006_merge_heads"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "brands",
        sa.Column("brand_verification_status", sa.String(length=20), nullable=True),
    )
    op.add_column("brands", sa.Column("brand_match_confidence", sa.Float(), nullable=True))
    op.add_column(
        "brands",
        sa.Column("brand_verification_reason", sa.String(length=1024), nullable=True),
    )
    op.add_column(
        "brands",
        sa.Column("brand_verification_candidates", postgresql.JSONB(), nullable=True),
    )
    op.add_column("brands", sa.Column("d2c_status", sa.String(length=32), nullable=True))
    op.add_column("brands", sa.Column("d2c_confidence", sa.Float(), nullable=True))
    op.add_column("brands", sa.Column("d2c_reason", sa.String(length=512), nullable=True))
    op.add_column("brands", sa.Column("outcome", sa.String(length=32), nullable=True))

    # Backfill from the legacy resolution columns where possible.
    op.execute(
        sa.text(
            "UPDATE brands SET brand_match_confidence = resolution_score "
            "WHERE brand_match_confidence IS NULL AND resolution_score IS NOT NULL"
        )
    )
    op.execute(
        sa.text(
            "UPDATE brands SET brand_verification_reason = resolution_reason "
            "WHERE brand_verification_reason IS NULL AND resolution_reason IS NOT NULL"
        )
    )
    op.execute(
        sa.text(
            "UPDATE brands SET brand_verification_status = CASE "
            "  WHEN resolution_status = 'rejected_low_confidence' THEN 'REJECTED' "
            "  WHEN resolution_score >= 0.8 THEN 'CONFIRMED' "
            "  WHEN resolution_score IS NOT NULL THEN 'REVIEW' "
            "  ELSE NULL END "
            "WHERE brand_verification_status IS NULL"
        )
    )


def downgrade() -> None:
    op.drop_column("brands", "outcome")
    op.drop_column("brands", "d2c_reason")
    op.drop_column("brands", "d2c_confidence")
    op.drop_column("brands", "d2c_status")
    op.drop_column("brands", "brand_verification_candidates")
    op.drop_column("brands", "brand_verification_reason")
    op.drop_column("brands", "brand_match_confidence")
    op.drop_column("brands", "brand_verification_status")