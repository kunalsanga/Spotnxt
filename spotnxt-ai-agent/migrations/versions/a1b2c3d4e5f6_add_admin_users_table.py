"""add admin API tables (admin_users, partners, activity_logs)

Revision ID: a1b2c3d4e5f6
Revises: 72b78a62425d
Create Date: 2026-02-09 11:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a1b2c3d4e5f6'
down_revision: Union[str, Sequence[str], None] = '72b78a62425d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create admin API tables: admin_users, partners, activity_logs."""
    conn = op.get_bind()
    
    # ===== 1. Create adminrole enum if not exists =====
    conn.execute(sa.text("""
        DO $$ 
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'adminrole') THEN
                CREATE TYPE adminrole AS ENUM ('super_admin', 'partner_manager', 'support');
            END IF;
        END $$;
    """))
    
    # ===== 2. Create partnerstatus enum if not exists =====
    conn.execute(sa.text("""
        DO $$ 
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'partnerstatus') THEN
                CREATE TYPE partnerstatus AS ENUM ('active', 'inactive', 'pending');
            END IF;
        END $$;
    """))
    
    # ===== 3. Create admin_users table =====
    conn.execute(sa.text("""
        CREATE TABLE IF NOT EXISTS admin_users (
            id SERIAL PRIMARY KEY,
            email VARCHAR NOT NULL,
            hashed_password VARCHAR NOT NULL,
            full_name VARCHAR,
            role adminrole NOT NULL DEFAULT 'support',
            is_active BOOLEAN DEFAULT true,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT TIMEZONE('Asia/Kolkata', now()),
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT TIMEZONE('Asia/Kolkata', now())
        );
    """))
    conn.execute(sa.text("CREATE UNIQUE INDEX IF NOT EXISTS ix_admin_users_email ON admin_users (email);"))
    conn.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_admin_users_id ON admin_users (id);"))
    
    # ===== 4. Create partners table =====
    conn.execute(sa.text("""
        CREATE TABLE IF NOT EXISTS partners (
            id SERIAL PRIMARY KEY,
            name VARCHAR NOT NULL,
            email VARCHAR NOT NULL,
            status partnerstatus DEFAULT 'pending',
            joined_at TIMESTAMP WITH TIME ZONE DEFAULT now()
        );
    """))
    conn.execute(sa.text("CREATE UNIQUE INDEX IF NOT EXISTS ix_partners_email ON partners (email);"))
    conn.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_partners_id ON partners (id);"))
    
    # ===== 5. Create activity_logs table =====
    conn.execute(sa.text("""
        CREATE TABLE IF NOT EXISTS activity_logs (
            id SERIAL PRIMARY KEY,
            actor_type VARCHAR NOT NULL DEFAULT 'user',
            actor_id INTEGER,
            action VARCHAR NOT NULL,
            resource_type VARCHAR,
            resource_id INTEGER,
            details JSONB,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT now()
        );
    """))
    conn.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_activity_logs_id ON activity_logs (id);"))
    conn.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_activity_logs_action ON activity_logs (action);"))
    conn.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_activity_logs_actor_id ON activity_logs (actor_id);"))


def downgrade() -> None:
    """Drop admin API tables."""
    op.execute("DROP TABLE IF EXISTS activity_logs;")
    op.execute("DROP TABLE IF EXISTS partners;")
    op.execute("DROP TABLE IF EXISTS admin_users;")
    # Note: Not dropping enums as they might be used elsewhere
