from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Optional

class Settings(BaseSettings):
    apify_api_token: str = "placeholder_token"
    apify_actor_id: str = "apify/instagram-scraper"
    apify_reddit_actor_id: str = "harshmaur/reddit-scraper"
    azure_openai_endpoint_fast: str = "placeholder_endpoint"
    azure_openai_key_fast: str = "placeholder_azure_key"
    azure_fast_model_deployment: str = "gpt-5-nano"
    azure_api_version: str = "2025-01-01-preview"
    x_login_cookies: str = ""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

settings = Settings()
