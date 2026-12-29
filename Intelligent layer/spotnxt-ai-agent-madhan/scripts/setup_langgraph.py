# scripts/setup_langgraph.py

import sys
import os
import psycopg

# ------------------------------------------------------
# Add project root to path
# ------------------------------------------------------
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, project_root)

from config import settings
from langgraph.checkpoint.postgres import PostgresSaver

def main():
    print("🔧 Setting up LangGraph checkpoint system...")

    if not settings.SYNC_DATABASE_URL:
        raise RuntimeError("SYNC_DATABASE_URL is not set")

    # Ensure psycopg-compatible URL
    conn_string = (
        settings.SYNC_DATABASE_URL
        .replace("+psycopg", "")
        .replace("+asyncpg", "")
    )

    if "sslmode" not in conn_string:
        conn_string += "?sslmode=require"

    with psycopg.connect(conn_string, autocommit=True) as conn:
        saver = PostgresSaver(conn)
        saver.setup()

    print("✅ LangGraph checkpoint tables created / verified successfully.")

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"❌ LangGraph setup failed: {e}")
        sys.exit(1)
