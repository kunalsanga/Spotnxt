"""0004 - Add data_source column for fixture/live separation and resolution scoring.

Revision ID: 0004
Revises: 0003
Create Date: 2026-09-05
"""
from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003_add_collection_columns"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Brands: add data_source, resolution_score, resolution_reason
    op.add_column("brands", sa.Column("data_source", sa.String(20), nullable=True, server_default="unknown"))
    op.add_column("brands", sa.Column("resolution_score", sa.Float(), nullable=True))
    op.add_column("brands", sa.Column("resolution_reason", sa.String(512), nullable=True))
    op.create_index("ix_brands_data_source", "brands", ["data_source"])

    # Ads: add data_source
    op.add_column("ads", sa.Column("data_source", sa.String(20), nullable=True, server_default="unknown"))
    op.create_index("ix_ads_data_source", "ads", ["data_source"])

    # Backfill: mark records with fixture-like indicators as 'fixture'
    # Records from fixture source typically have page_ids starting with '100000'
    # or meta_ad_ids that are purely numeric small values. We use the brand's
    # data_source if available, otherwise 'unknown'.
    op.execute("""
        UPDATE ads SET data_source = 'fixture'
        WHERE data_source IS NULL
        AND (
            brand_id IN (SELECT id FROM brands WHERE data_source = 'fixture')
            OR page_id LIKE '100000%'
            OR (meta_ad_id ~ '^[0-9]+$' AND CAST(meta_ad_id AS BIGINT) < 100000000)
        )
    """)
    op.execute("""
        UPDATE brands SET data_source = 'unknown'
        WHERE data_source IS NULL
    """)
    op.execute("""
        UPDATE ads SET data_source = 'unknown'
        WHERE data_source IS NULL
    """)


def downgrade() -> None:
    op.drop_index("ix_ads_data_source", table_name="ads")
    op.drop_column("ads", "data_source")
    op.drop_index("ix_brands_data_source", table_name="brands")
    op.drop_column("brands", "resolution_reason")
    op.drop_column("brands", "resolution_score")
    op.drop_column("brands", "data_source")
