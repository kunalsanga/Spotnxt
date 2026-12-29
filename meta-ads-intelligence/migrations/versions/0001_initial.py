"""Initial schema: campaigns, brands, ads, scrape_jobs.

Revision ID: 0001_initial
Revises:
Create Date: 2026-09-04

"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "campaigns",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("country", sa.String(length=8), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="PENDING"),
        sa.Column("budget_usd", sa.Numeric(18, 2), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("stats", postgresql.JSONB(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )

    op.create_table(
        "brands",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("page_id", sa.String(length=64), nullable=True),
        sa.Column("page_url", sa.String(length=1024), nullable=True),
        sa.Column("country", sa.String(length=8), nullable=True),
        sa.Column("category", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="PENDING"),
        sa.Column("ads_found", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_scraped_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_scrape_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.String(length=1024), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index("ix_brands_page_id", "brands", ["page_id"], unique=True)
    op.create_index("ix_brands_status", "brands", ["status"])
    op.create_index("ix_brands_last_scraped_at", "brands", ["last_scraped_at"])

    op.create_table(
        "ads",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("meta_ad_id", sa.String(length=64), nullable=False),
        sa.Column(
            "brand_id",
            sa.Integer(),
            sa.ForeignKey("brands.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "campaign_id",
            sa.Integer(),
            sa.ForeignKey("campaigns.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("page_id", sa.String(length=64), nullable=True),
        sa.Column("page_name", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="UNKNOWN"),
        sa.Column("started_date", sa.Date(), nullable=True),
        sa.Column("ended_date", sa.Date(), nullable=True),
        sa.Column("primary_text", sa.Text(), nullable=True),
        sa.Column("headline", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("cta", sa.String(length=255), nullable=True),
        sa.Column("landing_url", sa.Text(), nullable=True),
        sa.Column("landing_domain", sa.String(length=255), nullable=True),
        sa.Column("platforms", postgresql.ARRAY(sa.String(length=32)), nullable=True),
        sa.Column("languages", postgresql.ARRAY(sa.String(length=16)), nullable=True),
        sa.Column("country", sa.String(length=8), nullable=True),
        sa.Column("spend_lower", sa.Numeric(18, 2), nullable=True),
        sa.Column("spend_upper", sa.Numeric(18, 2), nullable=True),
        sa.Column("impressions_lower", sa.BigInteger(), nullable=True),
        sa.Column("impressions_upper", sa.BigInteger(), nullable=True),
        sa.Column("currency", sa.String(length=8), nullable=True),
        sa.Column("raw_json", postgresql.JSONB(), nullable=True),
        sa.Column(
            "first_seen_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "last_seen_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index("uq_ads_meta_ad_id", "ads", ["meta_ad_id"], unique=True)
    op.create_index("ix_ads_brand_id", "ads", ["brand_id"])
    op.create_index("ix_ads_campaign_id", "ads", ["campaign_id"])
    op.create_index("ix_ads_started_date", "ads", ["started_date"])
    op.create_index("ix_ads_landing_domain", "ads", ["landing_domain"])

    op.create_table(
        "scrape_jobs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "campaign_id",
            sa.Integer(),
            sa.ForeignKey("campaigns.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "brand_id",
            sa.Integer(),
            sa.ForeignKey("brands.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="PENDING"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(length=1024), nullable=True),
        sa.Column("ads_found", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index(
        "ix_scrape_jobs_status_next_retry", "scrape_jobs", ["status", "next_retry_at"]
    )
    op.create_index(
        "uq_scrape_jobs_brand_campaign", "scrape_jobs", ["brand_id", "campaign_id"], unique=True
    )
    op.create_index("ix_scrape_jobs_campaign_id", "scrape_jobs", ["campaign_id"])


def downgrade() -> None:
    op.drop_index("ix_scrape_jobs_campaign_id", table_name="scrape_jobs")
    op.drop_index("uq_scrape_jobs_brand_campaign", table_name="scrape_jobs")
    op.drop_index("ix_scrape_jobs_status_next_retry", table_name="scrape_jobs")
    op.drop_table("scrape_jobs")
    op.drop_index("ix_ads_landing_domain", table_name="ads")
    op.drop_index("ix_ads_started_date", table_name="ads")
    op.drop_index("ix_ads_campaign_id", table_name="ads")
    op.drop_index("ix_ads_brand_id", table_name="ads")
    op.drop_index("uq_ads_meta_ad_id", table_name="ads")
    op.drop_table("ads")
    op.drop_index("ix_brands_last_scraped_at", table_name="brands")
    op.drop_index("ix_brands_status", table_name="brands")
    op.drop_index("ix_brands_page_id", table_name="brands")
    op.drop_table("brands")
    op.drop_table("campaigns")