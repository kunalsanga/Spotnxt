# migrations/env.py
import os
import sys
import logging
from logging.config import fileConfig

from sqlalchemy import engine_from_config
from sqlalchemy import pool

from alembic import context

# --- 1. ADD YOUR PROJECT ROOT TO THE PYTHON PATH ---
# This ensures Alembic can find your 'db', 'models', and 'config' modules
sys.path.insert(0, os.path.realpath(os.path.join(os.path.dirname(__file__), '..')))

# --- 2. LOAD YOUR .ENV FILE VIA config.py ---
# This makes sure the SYNC_DATABASE_URL is loaded into os.environ
# so that alembic.ini can read it.
try:
    from config import settings
    # This line is just to ensure the settings are loaded
    _ = settings.SYNC_DATABASE_URL
except ImportError:
    print("Warning: Could not import config.py. Relying on system environment variables.")

# This is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# --- THE FIX: Manually set the URL from the environment ---
# This reads from os.environ, which was populated by config.py
import os
db_url = os.environ.get("SYNC_DATABASE_URL")
if not db_url:
    raise RuntimeError("SYNC_DATABASE_URL is not set")

config.set_main_option("sqlalchemy.url", db_url)

# --------------------------------------------------------

# Interpret the config file for Python logging.
# This line sets up loggers basically.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Interpret the config file for Python logging.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# --- 3. IMPORT YOUR BASE AND ALL MODELS ---
# Import your Base from db/base.py
from db.base import Base

# Import all your models so that Base.metadata gets populated
logger = logging.getLogger("alembic.env")
logger.info("Importing all models for Alembic metadata...")

import models.meta.ad_accounts
import models.meta.ad_set
import models.agent_task
import models.meta.campaign
import models.chat_history
import models.checkpoint
import models.coupon
import models.meta.creative_asset
import models.credits
import models.logs.payment_log # Correctly import sub-package model
import models.logs.activity # Correctly import ActivityLog model
import models.payment
import models.recommendation
import models.subscription
import models.user
import models.learning
import models.meta.ads
import models.admin
import models.partner
import models.meta.document_upload
import models.usage
# ... add any other models from your models/ directory ...

print("[DEBUG] TABLES:", list(Base.metadata.tables.keys()))

logger.info("Model imports complete.")

# Set the target_metadata to your Base's metadata
target_metadata = Base.metadata

# Grab the naming convention from your Base
naming_convention = Base.metadata.naming_convention
# -----------------------------------------------

def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        naming_convention=naming_convention, # <-- ADD THIS 
    )
    with context.begin_transaction():
        context.run_migrations()

def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args={"prepare_threshold": None}, # Disable prepared statements for Supabase Transaction Pooler
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            naming_convention=naming_convention, # <-- ADD THIS
            compare_type=True, # Recommended
        )
        with context.begin_transaction():
            context.run_migrations()

if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()