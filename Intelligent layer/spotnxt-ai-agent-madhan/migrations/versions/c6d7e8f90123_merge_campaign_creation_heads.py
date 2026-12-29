"""merge campaign_creation and user_columns heads

Revision ID: c6d7e8f90123
Revises: b422d76352c3, b5c6d7e8f901
Create Date: 2026-02-24 11:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c6d7e8f90123'
down_revision: Union[str, Sequence[str], None] = ('b422d76352c3', 'b5c6d7e8f901')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Merge heads — no schema changes needed."""
    pass


def downgrade() -> None:
    """Downgrade merge — no schema changes needed."""
    pass
