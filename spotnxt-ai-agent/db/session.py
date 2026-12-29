# db/session.py
"""
Database session configuration with proper PgBouncer/Supavisor compatibility.
Uses psycopg (psycopg3) async driver which works correctly with connection poolers.
"""

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

# Import the unified, validated settings object
from config import settings

# --- Synchronous SQLAlchemy Engine Setup (for standard/existing API routes) ---
engine = create_engine(
    settings.SYNC_DATABASE_URL,
    echo=False,
    pool_pre_ping=True,

    # ⭐ IMPORTANT for Supabase
    poolclass=NullPool,

    execution_options={
        "compiled_cache": None
    }
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


# --- Asynchronous SQLAlchemy Engine Setup ---
# Switching to psycopg (psycopg3) for better PgBouncer compatibility

def build_async_url(url_string: str) -> str:
    """
    Convert PostgreSQL URL for psycopg async driver.
    """
    if not url_string:
        raise RuntimeError("ASYNC_DATABASE_URL not configured")
    
    url_obj = make_url(url_string)
    # Ensure usage of psycopg driver
    # We replace 'asyncpg' with 'psycopg' if present, or just ensure it's postgresql+psycopg
    
    # We want 'postgresql+psycopg://'
    new_driver = "postgresql+psycopg"
    
    url_obj = url_obj.set(drivername=new_driver)
    
    # Remove asyncpg-specific params if present
    query_params = dict(url_obj.query)
    params_to_remove = [
        'prepared_statement_cache_size',
        'statement_cache_size',
        'sslmode' # psycopg uses 'sslmode' not 'ssl', but let's check
    ]
    # Psycopg supports 'sslmode'. But if query has 'ssl', we might need to convert back? 
    # Usually 'sslmode' is standard.
    
    # Cleaning up just in case
    if 'statement_cache_size' in query_params:
        query_params.pop('statement_cache_size')
    if 'prepared_statement_cache_size' in query_params:
        query_params.pop('prepared_statement_cache_size')

    url_obj = url_obj.set(query=query_params)
    
    return url_obj.render_as_string(hide_password=False)


# Build the async database URL
async_db_url = build_async_url(settings.ASYNC_DATABASE_URL) if settings.ASYNC_DATABASE_URL else None

# Create async engine with NullPool
async_engine = create_async_engine(
    async_db_url,

    echo=False,
    pool_pre_ping=True,

    poolclass=NullPool,

    # Arguments passed to psycopg.connect
    connect_args={
        # Disable server-side cursors/prepared statements for PgBouncer transaction mode
        "prepare_threshold": None,
        # Bypass Supabase pooler's default statement_timeout (prevents query cancellation)
        "options": "-c statement_timeout=0",
    },

    execution_options={
        "compiled_cache": None
    }
) if async_db_url else None

AsyncSessionLocal = async_sessionmaker(
    bind=async_engine,
    class_=AsyncSession,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False
) if async_engine else None


# --- FastAPI Dependency for Synchronous Routes ---
def get_db():
    """
    Provides a standard synchronous session for existing routes.
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# --- FastAPI Dependency for Asynchronous Routes ---
async def get_async_db() -> AsyncSession:
    """
    Provides an asynchronous session for async routes.
    Handles rollback + close automatically.
    """
    if not AsyncSessionLocal:
        raise RuntimeError("Async database is not configured")

    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
