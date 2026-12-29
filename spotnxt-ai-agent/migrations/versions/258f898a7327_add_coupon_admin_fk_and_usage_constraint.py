"""add_coupon_admin_fk_and_usage_constraint

Revision ID: 258f898a7327
Revises: ebfb860395f9
Create Date: 2026-06-24 10:54:25.301658

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '258f898a7327'
down_revision: Union[str, Sequence[str], None] = 'ebfb860395f9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # 1. Create the coupon_usages table
    op.create_table('coupon_usages',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('coupon_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('payment_id', sa.Integer(), nullable=False),
        sa.Column('used_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.ForeignKeyConstraint(['coupon_id'], ['coupons.id'], ),
        sa.ForeignKeyConstraint(['payment_id'], ['payments.id'], ),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('coupon_id', 'user_id', name='uq_coupon_user')
    )
    op.create_index('ix_coupon_usages_coupon_id', 'coupon_usages', ['coupon_id'], unique=False)
    op.create_index('ix_coupon_usages_id', 'coupon_usages', ['id'], unique=False)
    op.create_index('ix_coupon_usages_user_id', 'coupon_usages', ['user_id'], unique=False)

    # 2. Add created_by_admin_id FK to coupons
    op.add_column('coupons', sa.Column('created_by_admin_id', sa.Integer(), nullable=True))
    op.create_foreign_key('fk_coupons_created_by_admin_id', 'coupons', 'admin_users', ['created_by_admin_id'], ['id'])


def downgrade() -> None:
    """Downgrade schema."""
    # Remove admin FK from coupons
    op.drop_constraint('fk_coupons_created_by_admin_id', 'coupons', type_='foreignkey')
    op.drop_column('coupons', 'created_by_admin_id')

    # Drop coupon_usages table
    op.drop_index('ix_coupon_usages_user_id', table_name='coupon_usages')
    op.drop_index('ix_coupon_usages_id', table_name='coupon_usages')
    op.drop_index('ix_coupon_usages_coupon_id', table_name='coupon_usages')
    op.drop_table('coupon_usages')
