"""create_usage_logs_table

Revision ID: fcdb190cf739
Revises: 2a0dc63d99b0
Create Date: 2026-05-22 12:09:45.453058

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'fcdb190cf739'
down_revision: Union[str, Sequence[str], None] = '2a0dc63d99b0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'usage_logs',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('workflow', sa.String(), nullable=False),
        sa.Column('model_used', sa.String(), nullable=True),
        sa.Column('tokens', sa.Integer(), default=0),
        sa.Column('credits_charged', sa.Integer(), default=0),
        sa.Column('reserved_credits', sa.Integer(), default=0),
        sa.Column('status', sa.String(), default='PENDING'),
        sa.Column('execution_time_sec', sa.Float(), nullable=True),
        sa.Column('error_message', sa.String(), nullable=True),
        sa.Column('created_at', sa.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('completed_at', sa.TIMESTAMP(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_usage_logs'))
    )
    op.create_index(op.f('ix_usage_logs_id'), 'usage_logs', ['id'], unique=False)
    op.create_index(op.f('ix_usage_logs_status'), 'usage_logs', ['status'], unique=False)
    op.create_index(op.f('ix_usage_logs_user_id'), 'usage_logs', ['user_id'], unique=False)
    op.create_index(op.f('ix_usage_logs_workflow'), 'usage_logs', ['workflow'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_usage_logs_workflow'), table_name='usage_logs')
    op.drop_index(op.f('ix_usage_logs_user_id'), table_name='usage_logs')
    op.drop_index(op.f('ix_usage_logs_status'), table_name='usage_logs')
    op.drop_index(op.f('ix_usage_logs_id'), table_name='usage_logs')
    op.drop_table('usage_logs')
