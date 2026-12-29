"""merge heads

Revision ID: 7419cd98f7f6
Revises: 2d8fcb1a078d, 34ecb7bd5519
Create Date: 2026-01-10 12:43:34.122163

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '7419cd98f7f6'
down_revision: Union[str, Sequence[str], None] = ('2d8fcb1a078d', '34ecb7bd5519')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
