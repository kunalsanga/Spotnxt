from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import declarative_base
from config import settings
import sys

# 1. Fetch the URL
_db_url = settings.COMPETITOR_DB_URL

if not _db_url:
    print("❌ COMPETITOR_DB_URL is missing in .env")
    sys.exit(1)

# 2. Fix Driver for Async + Supabase Pooler
# If it says 'postgresql://', we force it to 'postgresql+psycopg_async://'
# This ensures it works with the Supabase Transaction Pooler without errors.
if "postgresql://" in _db_url and "+asyncpg" not in _db_url and "+psycopg" not in _db_url:
    _db_url = _db_url.replace("postgresql://", "postgresql+psycopg_async://")

# 3. Create Async Engine
competitor_engine = create_async_engine(
    _db_url,
    echo=False,
    pool_pre_ping=True,  # Auto-reconnect if pooler kills idle connection
    pool_recycle=300,     # Recycle every 5 mins
    connect_args={
        "prepare_threshold": None
    }
)

# 4. Session Maker
CompetitorSessionLocal = async_sessionmaker(
    bind=competitor_engine,
    class_=AsyncSession,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False
)

# 5. Base Class
CompetitorBase = declarative_base()

# 6. Dependency
async def get_competitor_db():
    async with CompetitorSessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()