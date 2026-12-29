"""Merge the two Alembic chains into a single head.

History:
- Chain A (primary): 0001_initial -> 0002_creative_media ->
  0003_add_collection_columns -> 0004_data_source_and_resolution -> 0005
- Chain B (index fix): 001 (non-unique page_id index) ->
  002_data_source_live (rename meta_internal -> live)

Both chains were previously disconnected, so ``alembic upgrade head``
failed with multiple heads. This merge revision joins them so a fresh
database (or an existing one on either chain) can reach a single head.

Revision ID: 0006_merge_heads
Revises: 0005, 002_data_source_live
Create Date: 2026-09-08
"""
from alembic import op

revision = "0006_merge_heads"
down_revision = ("0005", "002_data_source_live")
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Pure merge - both branches are already fully applied.
    pass


def downgrade() -> None:
    # Pure merge - nothing to undo beyond the branches themselves.
    pass