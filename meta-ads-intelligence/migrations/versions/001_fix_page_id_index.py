"""Fix page_id index: make non-unique to allow brand aliases.

Revision ID: 001
Revises: None
Create Date: 2026-09-05
"""
from alembic import op

# revision identifiers
revision = "001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Drop the unique index on page_id and recreate as non-unique.
    # Multiple brand aliases can legitimately share the same Meta page_id
    # (e.g., "Nike" and "Nike Running" both resolve to page_id 123).
    op.drop_index("ix_brands_page_id", table_name="brands")
    op.create_index("ix_brands_page_id", "brands", ["page_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_brands_page_id", table_name="brands")
    op.create_index("ix_brands_page_id", "brands", ["page_id"], unique=True)
