"""add rule_definitions, knowledge_vectors, agent_outcomes tables

Revision ID: eae7890717ee
Revises: 3f1ce97adf41
Create Date: 2025-12-17 07:36:19.897703
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "eae7890717ee"
down_revision: Union[str, Sequence[str], None] = "3f1ce97adf41"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """
    Add learning & intelligence tables.
    This migration is intentionally ADDITIVE.
    """

    # ---------- knowledge_vectors ----------
    op.create_table(
        "knowledge_vectors",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("insight_text", sa.Text(), nullable=True),
        sa.Column("embedding", postgresql.JSONB(), nullable=True),  # safer than raw vector in migrations
        sa.Column("industry", sa.String(), nullable=True),
        sa.Column("objective", sa.String(), nullable=True),
        sa.Column("outcome_score", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
    )

    op.create_index(
        "ix_knowledge_vectors_id",
        "knowledge_vectors",
        ["id"],
    )

    op.create_index(
        "ix_knowledge_vectors_industry",
        "knowledge_vectors",
        ["industry"],
    )

    # ---------- rule_definitions ----------
    op.create_table(
        "rule_definitions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(), nullable=False, unique=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("target_metric", sa.String(), nullable=False),
        sa.Column("operator", sa.String(), nullable=False),
        sa.Column("default_threshold", sa.Float(), nullable=True),
        sa.Column("base_confidence_score", sa.Float(), nullable=False, server_default="0.5"),
        sa.Column("total_firings", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("successful_outcomes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now()),
    )

    op.create_index(
        "ix_rule_definitions_id",
        "rule_definitions",
        ["id"],
    )

    op.create_index(
        "ix_rule_definitions_name",
        "rule_definitions",
        ["name"],
        unique=True,
    )

    # ---------- agent_outcomes ----------
    op.create_table(
    "agent_outcomes",
    sa.Column("id", sa.Integer(), primary_key=True),

    sa.Column(
        "recommendation_id",
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("recommendations.id", ondelete="CASCADE"),
        nullable=True,
    ),

    sa.Column(
        "rule_applied_id",
        sa.Integer(),
        sa.ForeignKey("rule_definitions.id", ondelete="SET NULL"),
        nullable=True,
    ),

    sa.Column("metrics_before", postgresql.JSONB(), nullable=True),
    sa.Column("metrics_after_7d", postgresql.JSONB(), nullable=True),
    sa.Column("did_improve", sa.Boolean(), nullable=True),
    sa.Column("percent_improvement", sa.Float(), nullable=True),
    sa.Column("applied_at", sa.DateTime(), server_default=sa.func.now()),
)

def downgrade() -> None:
    """
    Downgrade ONLY removes tables created by this migration.
    External / system tables are untouched.
    """

    op.drop_index("ix_agent_outcomes_id", table_name="agent_outcomes")
    op.drop_table("agent_outcomes")

    op.drop_index("ix_rule_definitions_name", table_name="rule_definitions")
    op.drop_index("ix_rule_definitions_id", table_name="rule_definitions")
    op.drop_table("rule_definitions")

    op.drop_index("ix_knowledge_vectors_industry", table_name="knowledge_vectors")
    op.drop_index("ix_knowledge_vectors_id", table_name="knowledge_vectors")
    op.drop_table("knowledge_vectors")
