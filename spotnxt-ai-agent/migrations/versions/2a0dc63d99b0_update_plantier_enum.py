"""update_plantier_enum

Revision ID: 2a0dc63d99b0
Revises: 57b021f89024
Create Date: 2026-05-22 10:30:11.695942

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '2a0dc63d99b0'
down_revision: Union[str, Sequence[str], None] = '57b021f89024'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Rename the enum value in PostgreSQL
    # PostgreSQL doesn't support renaming an enum value directly in older versions, 
    # but since Postgres 10 it does support: ALTER TYPE enum_name RENAME VALUE 'old' TO 'new';
    op.execute("ALTER TYPE plantier_enum RENAME VALUE 'PRO' TO 'GROWTH'")


def downgrade() -> None:
    op.execute("ALTER TYPE plantier_enum RENAME VALUE 'GROWTH' TO 'PRO'")
