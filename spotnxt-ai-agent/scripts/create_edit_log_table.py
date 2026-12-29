"""
Manual migration: Create campaign_edit_log table

Run this script directly to create the table:
    python scripts/create_edit_log_table.py
"""
import asyncio
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import text
from db.session import AsyncSessionLocal


CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS campaign_edit_log (
    id SERIAL PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    entity_type VARCHAR(20) NOT NULL,
    entity_fb_id VARCHAR(50) NOT NULL,
    field_name VARCHAR(100) NOT NULL,
    old_value JSONB,
    new_value JSONB,
    status VARCHAR(20) NOT NULL DEFAULT 'pending',
    error_message TEXT,
    ad_account_id VARCHAR(50),
    campaign_fb_id VARCHAR(50),
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_campaign_edit_log_user_id ON campaign_edit_log(user_id);
CREATE INDEX IF NOT EXISTS ix_campaign_edit_log_entity_type ON campaign_edit_log(entity_type);
CREATE INDEX IF NOT EXISTS ix_campaign_edit_log_entity_fb_id ON campaign_edit_log(entity_fb_id);
CREATE INDEX IF NOT EXISTS ix_campaign_edit_log_campaign_fb_id ON campaign_edit_log(campaign_fb_id);
"""


async def main():
    async with AsyncSessionLocal() as db:
        await db.execute(text(CREATE_TABLE_SQL))
        await db.commit()
        print("✅ campaign_edit_log table created successfully.")


if __name__ == "__main__":
    asyncio.run(main())
