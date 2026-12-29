"""apply_missing_columns

Revision ID: 34ecb7bd5519
Revises: edbeae632704
Create Date: 2025-12-21 07:51:11.532184

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '34ecb7bd5519'
down_revision: Union[str, Sequence[str], None] = 'edbeae632704'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

def upgrade() -> None:
    # 1. Add the missing columns to conversations (This fixes your FastAPI error)
    op.add_column('conversations', sa.Column('awaiting_consent', sa.Boolean(), nullable=True))
    op.add_column('conversations', sa.Column('user_consent', sa.Boolean(), nullable=True))
    op.add_column('conversations', sa.Column('policy_status', sa.String(), nullable=True))
    op.add_column('conversations', sa.Column('policy_reason', sa.String(), nullable=True))
    
    # NOTE: We have REMOVED the op.drop_table commands for LangGraph checkpoints.
    # NOTE: We have REMOVED the alter_column for agent_outcomes to avoid UUID casting errors.

def downgrade() -> None:
    op.drop_column('conversations', 'policy_reason')
    op.drop_column('conversations', 'policy_status')
    op.drop_column('conversations', 'user_consent')
    op.drop_column('conversations', 'awaiting_consent')