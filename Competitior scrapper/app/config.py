import logging
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    REDIS_URL: str
    DATABASE_URL: str
    HEADLESS: bool = True
    MAX_WORKERS: int = 3
    QUEUE_NAME: str = "scraping_jobs"
    CONSUMER_GROUP: str = "worker_group"
    LOG_LEVEL: str = "INFO"
    
    # Scraper Backend
    SCRAPER_TYPE: str = "playwright" # 'playwright' or 'pinchtab'
    
    # PinchTab Settings
    PINCHTAB_HOST: str = "http://localhost"
    PINCHTAB_PORT: int = 9867
    PINCHTAB_API_KEY: str = ""
    PINCHTAB_TIMEOUT: int = 30

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

settings = Settings()

# Centralized logging setup
logging.basicConfig(
    level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO),
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger("scraper")
