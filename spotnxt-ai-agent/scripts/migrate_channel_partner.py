"""
Channel Partner Program - Schema Migration

Run this SQL manually on your database to add the new columns and tables
for the Channel Partner Program.

This handles:
1. New columns on the `partners` table
2. New `partner_id` column on the `users` table  
3. New `partner_commissions` table
4. New `partner_payouts` table
5. Required enum types
"""

MIGRATION_SQL = """
-- ============================================================================
-- 1. Create Enum Types
-- ============================================================================

DO $$ BEGIN
    CREATE TYPE commissionstatus_enum AS ENUM ('pending', 'approved', 'paid', 'rejected');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
    CREATE TYPE payoutstatus_enum AS ENUM ('requested', 'processing', 'completed', 'rejected');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;


-- ============================================================================
-- 2. Alter `partners` table (add new columns)
-- ============================================================================

-- Authentication
ALTER TABLE partners ADD COLUMN IF NOT EXISTS hashed_password VARCHAR;
ALTER TABLE partners ADD COLUMN IF NOT EXISTS phone VARCHAR;
ALTER TABLE partners ADD COLUMN IF NOT EXISTS company_name VARCHAR;

-- Partner Classification
ALTER TABLE partners ADD COLUMN IF NOT EXISTS partner_type VARCHAR DEFAULT 'individual';

-- Referral Configuration
ALTER TABLE partners ADD COLUMN IF NOT EXISTS referral_code VARCHAR;
ALTER TABLE partners ADD COLUMN IF NOT EXISTS referral_link VARCHAR;

-- Commission Configuration
ALTER TABLE partners ADD COLUMN IF NOT EXISTS commission_type VARCHAR DEFAULT 'percentage';
ALTER TABLE partners ADD COLUMN IF NOT EXISTS commission_value FLOAT DEFAULT 10.0;
ALTER TABLE partners ADD COLUMN IF NOT EXISTS commission_duration VARCHAR DEFAULT 'lifetime';

-- Financial Tracking
ALTER TABLE partners ADD COLUMN IF NOT EXISTS total_earnings FLOAT DEFAULT 0.0;
ALTER TABLE partners ADD COLUMN IF NOT EXISTS pending_payout FLOAT DEFAULT 0.0;
ALTER TABLE partners ADD COLUMN IF NOT EXISTS paid_out FLOAT DEFAULT 0.0;

-- Banking Details
ALTER TABLE partners ADD COLUMN IF NOT EXISTS bank_account_name VARCHAR;
ALTER TABLE partners ADD COLUMN IF NOT EXISTS bank_account_number VARCHAR;
ALTER TABLE partners ADD COLUMN IF NOT EXISTS bank_ifsc VARCHAR;
ALTER TABLE partners ADD COLUMN IF NOT EXISTS upi_id VARCHAR;

-- Status & Metadata
ALTER TABLE partners ADD COLUMN IF NOT EXISTS is_active BOOLEAN DEFAULT TRUE;
ALTER TABLE partners ADD COLUMN IF NOT EXISTS last_login TIMESTAMP WITH TIME ZONE;

-- Add unique index on referral_code
CREATE UNIQUE INDEX IF NOT EXISTS ix_partners_referral_code ON partners (referral_code);


-- ============================================================================
-- 3. Alter `users` table (add partner_id FK)
-- ============================================================================

ALTER TABLE users ADD COLUMN IF NOT EXISTS partner_id INTEGER;

-- Add foreign key constraint (with a safe check)
DO $$ BEGIN
    ALTER TABLE users ADD CONSTRAINT fk_users_partner_id
        FOREIGN KEY (partner_id) REFERENCES partners(id);
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

CREATE INDEX IF NOT EXISTS ix_users_partner_id ON users (partner_id);


-- ============================================================================
-- 4. Create `partner_commissions` table
-- ============================================================================

CREATE TABLE IF NOT EXISTS partner_commissions (
    id SERIAL PRIMARY KEY,
    partner_id INTEGER NOT NULL REFERENCES partners(id),
    user_id INTEGER NOT NULL REFERENCES users(id),
    payment_id INTEGER NOT NULL UNIQUE REFERENCES payments(id),
    
    payment_amount FLOAT NOT NULL,
    commission_type VARCHAR NOT NULL,
    commission_rate FLOAT NOT NULL,
    commission_amount FLOAT NOT NULL,
    
    status commissionstatus_enum NOT NULL DEFAULT 'pending',
    note VARCHAR,
    
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    approved_at TIMESTAMP WITH TIME ZONE
);

CREATE INDEX IF NOT EXISTS ix_partner_commissions_partner_id ON partner_commissions (partner_id);
CREATE INDEX IF NOT EXISTS ix_partner_commissions_user_id ON partner_commissions (user_id);


-- ============================================================================
-- 5. Create `partner_payouts` table
-- ============================================================================

CREATE TABLE IF NOT EXISTS partner_payouts (
    id SERIAL PRIMARY KEY,
    partner_id INTEGER NOT NULL REFERENCES partners(id),
    
    amount FLOAT NOT NULL,
    status payoutstatus_enum NOT NULL DEFAULT 'requested',
    payout_method VARCHAR,
    
    requested_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    processed_at TIMESTAMP WITH TIME ZONE,
    processed_by INTEGER REFERENCES admin_users(id),
    admin_notes VARCHAR,
    transaction_ref VARCHAR
);

CREATE INDEX IF NOT EXISTS ix_partner_payouts_partner_id ON partner_payouts (partner_id);


-- ============================================================================
-- Done!
-- ============================================================================
SELECT 'Channel Partner Program migration completed successfully!' AS status;
"""

if __name__ == "__main__":
    print(MIGRATION_SQL)
