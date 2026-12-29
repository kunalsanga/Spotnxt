# run.py - Windows-compatible startup script
"""
Use this script to start the application on Windows:
    python run.py

This sets the correct event loop policy BEFORE uvicorn starts,
which fixes the psycopg async connection issue on Windows.
"""

import sys
import os

# CRITICAL: Set Windows event loop policy FIRST, before ANY other imports
if sys.platform == "win32":
    import asyncio
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    print("Windows event loop policy set to WindowsSelectorEventLoopPolicy")

# Now it's safe to import and run uvicorn
import uvicorn

if __name__ == "__main__":
    port = int(os.getenv("PORT", 8000))
    uvicorn.run("main:app", host="127.0.0.1", port=port, reload=True)
