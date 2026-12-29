# config.py

# --- WINDOWS EVENT LOOP FIX ---
import sys
if sys.platform == "win32":
    import asyncio
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

import logging
import os
from typing import Optional, Dict, List
from pydantic_settings import BaseSettings
from dotenv import load_dotenv

# ------------------------------------------------------------------
# Logging setup
# ------------------------------------------------------------------
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ------------------------------------------------------------------
# Load .env ONLY for local development
# ------------------------------------------------------------------
config_dir = os.path.dirname(os.path.abspath(__file__))
dotenv_path = os.path.join(config_dir, ".env")

if os.path.exists(dotenv_path):
    load_dotenv(dotenv_path=dotenv_path)
    logger.info(f"✅ .env file loaded from: {dotenv_path}")
else:
    logger.info("ℹ️ .env file not found. Using system environment variables.")

# ------------------------------------------------------------------
# Settings
# ------------------------------------------------------------------
class Settings(BaseSettings):
    # --- Environment ---
    ENV: str = "local"

    # --- Azure OpenAI (Legacy / General) ---
    AZURE_OPENAI_ENDPOINT: Optional[str] = None
    AZURE_OPENAI_KEY: Optional[str] = None
    AZURE_API_VERSION: Optional[str] = None
    
    # --- Azure OpenAI (Fast Model - Chat) ---
    AZURE_OPENAI_ENDPOINT_FAST: Optional[str] = None
    AZURE_OPENAI_KEY_FAST: Optional[str] = None
    AZURE_FAST_MODEL_DEPLOYMENT: Optional[str] = None

    # --- Azure OpenAI (Powerful Model - Deep Reasoning) ---
    AZURE_OPENAI_ENDPOINT_POWERFUL: Optional[str] = None
    AZURE_OPENAI_KEY_POWERFUL: Optional[str] = None
    AZURE_POWERFUL_MODEL_DEPLOYMENT: Optional[str] = None
    AZURE_API_VERSION_POWERFUL: Optional[str] = None

    # --- Azure OpenAI (Visual Model - Vision) ---
    AZURE_OPENAI_ENDPOINT_VISUAL: Optional[str] = None
    AZURE_OPENAI_KEY_VISUAL: Optional[str] = None
    AZURE_VISION_MODEL_DEPLOYMENT: Optional[str] = None
    AZURE_API_VERSION_VISUAL: Optional[str] = None

    # --- Main User Database ---
    SYNC_DATABASE_URL: Optional[str] = None
    ASYNC_DATABASE_URL: Optional[str] = None

    # --- Competitor Intelligence Database ---
    COMPETITOR_DB_URL: Optional[str] = None
    MIN_DAYS_ACTIVE: int = 4

    # --- Email ---
    EMAIL_USER: Optional[str] = None
    EMAIL_PASSWORD: Optional[str] = None

    # --- OAuth (Google & Meta) ---
    GOOGLE_CLIENT_ID: Optional[str] = None
    GOOGLE_CLIENT_SECRET: Optional[str] = None
    GOOGLE_REDIRECT_URI: Optional[str] = None
    
    # --- Google Ads SDK specifics ---
    GOOGLE_DEVELOPER_TOKEN: Optional[str] = None
    GOOGLE_LOGIN_CUSTOMER_ID: Optional[str] = None

    META_CLIENT_ID: Optional[str] = None
    META_CLIENT_SECRET: Optional[str] = None
    META_REDIRECT_URI: Optional[str] = None

    # --- Application ---
    BACKEND_URL: Optional[str] = None
    FRONTEND_URL: Optional[str] = None
    JWT_SECRET: Optional[str] = None
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRATION_MINUTES: int = 60 * 24 * 7  # 7 days

    # --- Payment ---
    PAYNIMO_MERCHANT_ID: Optional[str] = None
    PAYNIMO_ENCRYPTION_KEY: Optional[str] = None
    PAYNIMO_ENCRYPTION_IV: Optional[str] = None
    PAYNIMO_SCHEME: Optional[str] = None

    # --- PayGlocal (International Payments) ---
    PAYGLOCAL_MERCHANT_ID: Optional[str] = None
    PAYGLOCAL_PARENT_MID: Optional[str] = None
    PAYGLOCAL_PRIVATE_KEY_PATH: Optional[str] = None
    PAYGLOCAL_PRIVATE_KEY_KID: Optional[str] = None
    PAYGLOCAL_PUBLIC_KEY_PATH: Optional[str] = None
    PAYGLOCAL_PUBLIC_KEY_KID: Optional[str] = None
    PAYGLOCAL_API_BASE_URL: str = "https://api.uat.payglocal.in"

    # --- GCP ---
    INSTANCE_CONNECTION_NAME: Optional[str] = None

    class Config:
        env_file = ".env"
        extra = "ignore"


# ------------------------------------------------------------------
# Instantiate settings (SAFE — no crash)
# ------------------------------------------------------------------
settings = Settings()

import urllib.parse
def clean_db_url(url: str) -> str:
    """Removes psycopg-incompatible parameters and shifts Supabase tenant to username"""
    if not url or "?" not in url: 
        return url
    
    parsed = urllib.parse.urlparse(url)
    params = dict(urllib.parse.parse_qsl(parsed.query, keep_blank_values=True))
    
    # Extract project reference if present
    project_ref = None
    if str(params.get("options", "")).startswith("reference="):
        project_ref = params["options"].replace("reference=", "").strip()
    
    # Clean unsupported psycopg3 arguments
    clean_params = {k: v for k, v in params.items() if k.lower() not in ["options", "server_settings"]}
    
    # Supabase PgBouncer (6543) requires `postgres.[project_ref]` as the username
    netloc = parsed.netloc
    if project_ref and "@" in netloc and ":" in netloc.split("@")[0]:
        creds, host = netloc.split("@", 1)
        user, pwd = creds.split(":", 1)
        if user == "postgres":  # Inject if they just used 'postgres'
            netloc = f"postgres.{project_ref}:{pwd}@{host}"
            
    new_query = urllib.parse.urlencode(clean_params)
    
    return urllib.parse.urlunparse((
        parsed.scheme,
        netloc,
        parsed.path,
        parsed.params,
        new_query,
        parsed.fragment
    ))

settings.SYNC_DATABASE_URL = clean_db_url(settings.SYNC_DATABASE_URL)
settings.ASYNC_DATABASE_URL = clean_db_url(settings.ASYNC_DATABASE_URL)
settings.COMPETITOR_DB_URL = clean_db_url(settings.COMPETITOR_DB_URL)

# ------------------------------------------------------------------
# Validate required environment variables (call on startup)
# ------------------------------------------------------------------
def validate_required_settings(required_vars: List[str]) -> None:
    missing = [var for var in required_vars if not getattr(settings, var)]
    if missing:
        raise RuntimeError(
            f"❌ Missing required environment variables: {missing}"
        )


# ------------------------------------------------------------------
# Subscription limits
# ------------------------------------------------------------------
SUBSCRIPTION_MESSAGE_LIMITS: Dict[str, int] = {
    "starter": 100,
    "growth": 100,
    "pro": -1,
    "pay_as_you_go": -1
}

# ------------------------------------------------------------------
# Credit Weights (AI Feature Costs)
# ------------------------------------------------------------------
FEATURE_CREDIT_COSTS = {
    "ANALYSIS": 5,          # Comprehensive Ad Account Audit
    "CAMPAIGN_CREATION": 3, # New Campaign Generation
    "COMPETITOR": 3,        # Competitor Intelligence Analysis
    "DOCUMENT": 2,          # PDF/CSV/Doc Analysis via Document Intelligence
    "CREATIVE_GEN": 1,      # Standalone Ad Copy/Creative Generation
    "VISUAL_ANALYSIS": 1,   # Standalone Image/Video Vision Analysis
    "IMAGE_GEN": 2,         # AI Image Generation (Gemini/Flux)
    "CHAT": 0,              # General Assistant Chat (Free)
}

DEFAULT_TASK_COST = 1

logger.info(f"🚀 Configuration loaded successfully. ENV={settings.ENV}")
