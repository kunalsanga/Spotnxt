"""0005 - Add content_fingerprint for skip-unchanged optimization.

Revision ID: 0005
Revises: 0004
Create Date: 2026-09-05
"""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ads", sa.Column("content_fingerprint", sa.String(64), nullable=True))
    op.create_index("ix_ads_content_fingerprint", "ads", ["content_fingerprint"])


def downgrade() -> None:
    op.drop_index("ix_ads_content_fingerprint", table_name="ads")
    op.drop_column("ads", "content_fingerprint")
