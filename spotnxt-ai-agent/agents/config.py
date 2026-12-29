# agents/config.py

import os
import logging
from typing import Optional
from dotenv import load_dotenv
from pydantic_settings import BaseSettings

logger = logging.getLogger(__name__)

load_dotenv()

class AgentConfig(BaseSettings):
    """
    Loads ALL agent-specific configuration from environment variables. 
    This is the central nervous system for LLMs, Video Rendering, and Queues.
    """

    # --- 1. Chat Model Credentials (Azure OpenAI) ---
    AZURE_OPENAI_ENDPOINT: str
    AZURE_OPENAI_KEY: str
    AZURE_API_VERSION: str

    AZURE_OPENAI_ENDPOINT_FAST: Optional[str] = None
    AZURE_OPENAI_KEY_FAST: Optional[str] = None
    AZURE_FAST_MODEL_DEPLOYMENT: str

    AZURE_OPENAI_ENDPOINT_POWERFUL: Optional[str] = None
    AZURE_OPENAI_KEY_POWERFUL: Optional[str] = None
    AZURE_POWERFUL_MODEL_DEPLOYMENT: str
    AZURE_API_VERSION_POWERFUL: Optional[str] = None
    USE_AZURE_AD_AUTH_POWERFUL: bool = False

    AZURE_OPENAI_ENDPOINT_VISUAL: Optional[str] = None
    AZURE_OPENAI_KEY_VISUAL: Optional[str] = None
    AZURE_VISION_MODEL_DEPLOYMENT: Optional[str] = "gpt-4-vision-preview"
    AZURE_API_VERSION_VISUAL: Optional[str] = None

    # --- 2. Embedding Model Credentials (Vector Memory) ---
    AZURE_OPENAI_EMBED_KEY: str
    AZURE_OPENAI_EMBED_ENDPOINT: str
    AZURE_OPENAI_EMBED_API_VERSION: str = "2023-05-15"
    AZURE_OPENAI_EMBED_DEPLOYMENT_NAME: str = "text-embedding-ada-002"

    # --- 3. Video Generation Engine (Google GenAI / Veo) ---
    GOOGLE_GENAI_API_KEY: Optional[str] = None
    VEO_MODEL_DEPLOYMENT: str = "veo-3.1-fast-generate-preview"
    VEO_API_VERSION: str = "v1beta"

    # --- 4. Orchestration & Workers (Redis) ---
    REDIS_URL: str = "redis://localhost:6379/0"

    LLM_TEMPERATURE: float = 0.2
    LLM_MAX_TOKENS: int = 4096
    SYSTEM_PROMPT: str = "You are a highly capable autonomous performance marketing agent."

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        extra = "ignore" 

try:
    agent_config = AgentConfig()
    logger.info("✅ Agent Configuration (LLM, Video, Orchestration) loaded successfully.") 
except Exception as e:
    logger.critical(f"CRITICAL ERROR loading AgentConfig. Check .env keys. Error: {e}")
    agent_config = None 

if agent_config:
    if __name__ == "__main__":
        logger.info("\n" + "="*65)
        logger.info("🚀 SPOTNXT AGENT CONFIGURATION DETAILS")
        logger.info("="*65)
        logger.info(f"  - Chat Endpoint      : {agent_config.AZURE_OPENAI_ENDPOINT}")
        logger.info(f"  - Fast Deployment    : {agent_config.AZURE_FAST_MODEL_DEPLOYMENT}")
        logger.info(f"  - Video Engine (Veo) : {'Active' if agent_config.GOOGLE_GENAI_API_KEY else 'Inactive (Missing Key)'}")
        logger.info(f"  - Async Queue Broker : {agent_config.REDIS_URL}")
        logger.info("="*65 + "\n")