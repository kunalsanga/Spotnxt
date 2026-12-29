"""add ad_set_daily_summary table2

Revision ID: 72b78a62425d
Revises: e0477fc7aa66
Create Date: 2026-01-24 15:54:27.995084

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '72b78a62425d'
down_revision: Union[str, Sequence[str], None] = 'e0477fc7aa66'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
     op.create_table(
        "ad_set_daily_summary",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "ad_set_id",
            sa.Integer(),
            sa.ForeignKey("meta_ad_sets.id", ondelete="CASCADE"),
            nullable=False
        ),
        sa.Column("date", sa.Date(), nullable=False),

        sa.Column("spend", sa.Numeric(10, 2), default=0),
        sa.Column("impressions", sa.Integer(), default=0),
        sa.Column("clicks", sa.Integer(), default=0),
        sa.Column("reach", sa.Integer(), default=0),
        sa.Column("conversions", sa.Integer(), default=0),

        sa.Column("ctr", sa.Float(), default=0.0),
        sa.Column("cpc", sa.Numeric(10, 2), default=0),
        sa.Column("cpm", sa.Numeric(10, 2), default=0),
        sa.Column("cpa", sa.Numeric(10, 2), default=0),
        sa.Column("roas", sa.Float(), default=0.0),
        sa.Column("frequency", sa.Float(), default=0.0),

        sa.UniqueConstraint("ad_set_id", "date", name="_adset_date_uc")
    )



def downgrade() -> None:
    op.drop_table("ad_set_daily_summary")
