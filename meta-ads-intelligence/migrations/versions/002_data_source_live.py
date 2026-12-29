"""Rename data_source='meta_internal' to 'live'.

MetaInternalSource.name was 'meta_internal' but all API endpoints
default to filtering on data_source='live'.  This migration unifies
the naming so live data is queryable.

NOTE: the referenced revision file ``001_fix_page_id_index.py``
declares ``revision = "001"`` - the down_revision pointer must match
that exact id, not the filename.

Revision ID: 002_data_source_live
Revises: 001
Create Date: 2026-09-05
"""
from alembic import op
import sqlalchemy as sa

revision = "002_data_source_live"
down_revision = "001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Update all tables that have a data_source column
    for table in ("brands", "ads"):
        op.execute(
            sa.text(
                f"UPDATE {table} SET data_source = 'live' "
                "WHERE data_source = 'meta_internal'"
            )
        )


def downgrade() -> None:
    for table in ("brands", "ads"):
        op.execute(
            sa.text(
                f"UPDATE {table} SET data_source = 'meta_internal' "
                "WHERE data_source = 'live'"
            )
        )
