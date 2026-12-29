"""add campaign creation tables (campaign_publish_log, image_upload_registry, policy_violation_log)

Revision ID: b5c6d7e8f901
Revises: a1b2c3d4e5f6
Create Date: 2026-02-24 11:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b5c6d7e8f901'
down_revision: Union[str, Sequence[str], None] = 'a1b2c3d4e5f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create campaign creation tables with IF NOT EXISTS for idempotency."""
    conn = op.get_bind()

    # ===== 1. Create enums =====
    conn.execute(sa.text("""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'publishstatus') THEN
                CREATE TYPE publishstatus AS ENUM (
                    'PENDING', 'VALIDATING', 'REJECTED', 'PUBLISHING', 'SUCCESS', 'FAILED'
                );
            END IF;
        END $$;
    """))

    conn.execute(sa.text("""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'publishsource') THEN
                CREATE TYPE publishsource AS ENUM (
                    'AI_GENERATED', 'AUDIT_EDIT', 'MANUAL'
                );
            END IF;
        END $$;
    """))

    conn.execute(sa.text("""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'policydecision') THEN
                CREATE TYPE policydecision AS ENUM (
                    'ALLOWED', 'RESTRICTED', 'REJECTED'
                );
            END IF;
        END $$;
    """))

    # ===== 2. policy_violation_log (referenced by campaign_publish_log) =====
    conn.execute(sa.text("""
        CREATE TABLE IF NOT EXISTS policy_violation_log (
            id SERIAL PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id),
            ad_account_id INTEGER REFERENCES meta_ad_accounts(id),
            ad_copy_text TEXT,
            targeting_json JSONB,
            destination_url TEXT,
            decision policydecision NOT NULL,
            violations JSONB NOT NULL DEFAULT '[]'::jsonb,
            checked_at TIMESTAMP WITH TIME ZONE DEFAULT now()
        );
    """))
    conn.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_policy_violation_log_id ON policy_violation_log (id);"))
    conn.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_policy_violation_log_user_id ON policy_violation_log (user_id);"))
    conn.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_policy_violation_log_ad_account_id ON policy_violation_log (ad_account_id);"))

    # ===== 3. campaign_publish_log =====
    conn.execute(sa.text("""
        CREATE TABLE IF NOT EXISTS campaign_publish_log (
            id SERIAL PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id),
            ad_account_id INTEGER NOT NULL REFERENCES meta_ad_accounts(id),
            idempotency_key VARCHAR(64) NOT NULL,
            source publishsource NOT NULL DEFAULT 'MANUAL',
            ai_generated_params JSONB,
            user_edited_params JSONB,
            final_published_params JSONB,
            fb_campaign_id VARCHAR(50),
            fb_adset_id VARCHAR(50),
            fb_creative_id VARCHAR(50),
            fb_ad_id VARCHAR(50),
            status publishstatus NOT NULL DEFAULT 'PENDING',
            failed_stage VARCHAR(50),
            meta_error_json JSONB,
            policy_log_id INTEGER REFERENCES policy_violation_log(id),
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now(),
            finished_at TIMESTAMP WITH TIME ZONE
        );
    """))
    conn.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_campaign_publish_log_id ON campaign_publish_log (id);"))
    conn.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_campaign_publish_log_user_id ON campaign_publish_log (user_id);"))
    conn.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_campaign_publish_log_ad_account_id ON campaign_publish_log (ad_account_id);"))
    conn.execute(sa.text("CREATE UNIQUE INDEX IF NOT EXISTS ix_campaign_publish_log_idempotency_key ON campaign_publish_log (idempotency_key);"))
    conn.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_campaign_publish_log_fb_campaign_id ON campaign_publish_log (fb_campaign_id);"))

    # ===== 4. image_upload_registry =====
    conn.execute(sa.text("""
        CREATE TABLE IF NOT EXISTS image_upload_registry (
            id SERIAL PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id),
            ad_account_id INTEGER NOT NULL REFERENCES meta_ad_accounts(id),
            image_hash VARCHAR(100) NOT NULL,
            image_url TEXT,
            original_filename VARCHAR(255),
            file_size_bytes BIGINT,
            mime_type VARCHAR(50),
            publish_log_id INTEGER REFERENCES campaign_publish_log(id),
            uploaded_at TIMESTAMP WITH TIME ZONE DEFAULT now()
        );
    """))
    conn.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_image_upload_registry_id ON image_upload_registry (id);"))
    conn.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_image_upload_registry_user_id ON image_upload_registry (user_id);"))
    conn.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_image_upload_registry_ad_account_id ON image_upload_registry (ad_account_id);"))
    conn.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_image_upload_registry_image_hash ON image_upload_registry (image_hash);"))


def downgrade() -> None:
    """Drop campaign creation tables."""
    op.execute("DROP TABLE IF EXISTS image_upload_registry;")
    op.execute("DROP TABLE IF EXISTS campaign_publish_log;")
    op.execute("DROP TABLE IF EXISTS policy_violation_log;")
    # Drop enums
    op.execute("DROP TYPE IF EXISTS publishstatus;")
    op.execute("DROP TYPE IF EXISTS publishsource;")
    op.execute("DROP TYPE IF EXISTS policydecision;")
