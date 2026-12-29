"""merge_heads_before_coupon_usage

Revision ID: ebfb860395f9
Revises: 001_video_ad_jobs, fcdb190cf739
Create Date: 2026-06-24 10:52:20.941074

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'ebfb860395f9'
down_revision: Union[str, Sequence[str], None] = ('001_video_ad_jobs', 'fcdb190cf739')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
