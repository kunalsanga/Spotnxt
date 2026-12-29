"""Merge multiple heads

Revision ID: ed9ed0f0fa61
Revises: 001_video_ad_jobs, fcdb190cf739
Create Date: 2026-06-02 13:25:02.241033

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'ed9ed0f0fa61'
down_revision: Union[str, Sequence[str], None] = ('001_video_ad_jobs', 'fcdb190cf739')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
