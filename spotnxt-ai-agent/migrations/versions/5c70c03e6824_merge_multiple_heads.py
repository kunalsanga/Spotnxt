"""Merge multiple heads

Revision ID: 5c70c03e6824
Revises: 258f898a7327, ed9ed0f0fa61
Create Date: 2026-07-03 12:45:13.046514

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '5c70c03e6824'
down_revision: Union[str, Sequence[str], None] = ('258f898a7327', 'ed9ed0f0fa61')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
