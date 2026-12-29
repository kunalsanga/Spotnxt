#!/bin/sh
set -e

# 1. Conditional Migrations
# Set RUN_MIGRATIONS=true only for UAT/Prod in ECS Task Definitions
if [ "$RUN_MIGRATIONS" = "true" ]; then
    echo "🚀 Running Database Migrations..."
    alembic upgrade head || { echo "⚠️ Migration failed!"; exit 1; }
else
    echo "⏭️ Skipping Migrations (RUN_MIGRATIONS is not true)..."
fi

# 2. Start Application
# Using exec ensures the app receives OS signals (SIGTERM) for graceful shutdown
echo "🔥 Starting Uvicorn on 0.0.0.0:8080..."
exec uvicorn main:app --host 0.0.0.0 --port 8080