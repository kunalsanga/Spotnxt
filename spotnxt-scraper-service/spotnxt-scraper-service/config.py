import os

class Settings:
    SERVICE_NAME: str = "SpotNxt Scraper Service"
    PORT: int = int(os.getenv("SCRAPER_PORT", "8001"))
    HOST: str = os.getenv("SCRAPER_HOST", "0.0.0.0")
    MAX_CONCURRENT_SCRAPES: int = int(os.getenv("MAX_CONCURRENT_SCRAPES", "3"))
    OVERALL_TIMEOUT_SECONDS: int = int(os.getenv("OVERALL_TIMEOUT_SECONDS", "120"))
    PROXY_SERVER: str = os.getenv("SCRAPER_PROXY_SERVER", "")
    HEADLESS: bool = os.getenv("HEADLESS", "true").lower() == "true"

settings = Settings()
