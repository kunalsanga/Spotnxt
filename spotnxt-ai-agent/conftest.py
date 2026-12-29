# conftest.py - Sets Windows event loop policy before anything else
# This file is auto-loaded by Python and ensures the policy is set early

import sys

if sys.platform == "win32":
    import asyncio
    # ProactorEventLoop doesn't support some operations psycopg needs
    # SelectorEventLoop is required for psycopg on Windows
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
