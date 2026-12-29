# services/llm.py

import os
import logging
from typing import List, Any, Dict, Union
from openai import AsyncAzureOpenAI

# --- Logger Setup ---
logger = logging.getLogger(__name__)

# ==========================================
# 1. EXISTING CLASS (Maintained for Backward Compatibility)
# ==========================================
# ==========================================
# 1. EXISTING CLASS (Maintained for Backward Compatibility)
# ==========================================
class AzureLLM:
    # UPDATED: Default temperature to 1.0 to support GPT-5 Nano / Reasoning models
    def __init__(self, temperature: float = 1.0):
        # Default to FAST model credentials
        self.client = AsyncAzureOpenAI(
            api_key=os.getenv("AZURE_OPENAI_KEY_FAST") or os.getenv("AZURE_OPENAI_KEY"),
            api_version=os.getenv("AZURE_API_VERSION"),
            azure_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT_FAST") or os.getenv("AZURE_OPENAI_ENDPOINT"),
        )
        self.deployment = os.getenv("AZURE_FAST_MODEL_DEPLOYMENT")
        self.temperature = temperature

    async def ainvoke(self, prompt: str) -> str:
        response = await self.client.chat.completions.create(
            model=self.deployment,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a helpful Meta Ads assistant. "
                        "You explain data clearly, calmly, and conversationally. "
                        "You never invent data or take actions unless explicitly asked."
                    ),
                },
                {
                    "role": "user",
                    "content": prompt,
                },
            ],
            temperature=self.temperature,
            max_completion_tokens=8192,
        )

        return response.choices[0].message.content.strip()


def get_llm(temperature: float = 1.0) -> AzureLLM:
    """
    Centralized Azure OpenAI LLM for existing app routes.
    """
    return AzureLLM(temperature=temperature)


# ==========================================
# 2. NEW CLASS (Required for Competitor Analysis Agent)
# ==========================================
class LLMService:
    # UPDATED: Default temperature to 1.0
    def __init__(self, deployment_name: str = None, temperature: float = 1.0):
        """
        Initializes the Azure OpenAI Client specifically for the AI Agent tools.
        Dynamically selects credentials based on the requested deployment.
        """
        # Determine deployment first
        self.deployment = deployment_name or os.getenv("AZURE_FAST_MODEL_DEPLOYMENT")
        self.temperature = temperature

        # Select credentials
        api_key = None
        azure_endpoint = None
        api_version = None

        if self.deployment == os.getenv("AZURE_FAST_MODEL_DEPLOYMENT"):
            api_key = os.getenv("AZURE_OPENAI_KEY_FAST") or os.getenv("AZURE_OPENAI_KEY")
            azure_endpoint = os.getenv("AZURE_OPENAI_ENDPOINT_FAST") or os.getenv("AZURE_OPENAI_ENDPOINT")
            api_version = os.getenv("AZURE_API_VERSION")
        elif self.deployment == os.getenv("AZURE_VISION_MODEL_DEPLOYMENT"):
            api_key = os.getenv("AZURE_OPENAI_KEY_VISUAL") or os.getenv("AZURE_OPENAI_KEY")
            azure_endpoint = os.getenv("AZURE_OPENAI_ENDPOINT_VISUAL") or os.getenv("AZURE_OPENAI_ENDPOINT")
            api_version = os.getenv("AZURE_API_VERSION_VISUAL") or os.getenv("AZURE_API_VERSION")
        else:
            # Assume Powerful for any other deployment
            api_key = os.getenv("AZURE_OPENAI_KEY_POWERFUL") or os.getenv("AZURE_OPENAI_KEY")
            azure_endpoint = os.getenv("AZURE_OPENAI_ENDPOINT_POWERFUL") or os.getenv("AZURE_OPENAI_ENDPOINT")
            api_version = os.getenv("AZURE_API_VERSION_POWERFUL") or os.getenv("AZURE_API_VERSION")
        
        if azure_endpoint and "openai/v1" in azure_endpoint:
            from openai import AsyncOpenAI
            self.client = AsyncOpenAI(
                api_key=api_key,
                base_url=azure_endpoint
            )
        else:
            self.client = AsyncAzureOpenAI(
                api_key=api_key,
                api_version=api_version,
                azure_endpoint=azure_endpoint,
            )

    async def predict(self, prompt_text: str, max_tokens: int = 8192, json_mode: bool = False) -> str:
        """
        Simple helper to get a string response from a string prompt.
        Used by: fingerprint_engine.py, campaign_generator.py
        """
        kwargs = {}
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
            
        try:
            response = await self.client.chat.completions.create(
                model=self.deployment,
                messages=[{"role": "user", "content": prompt_text}],
                temperature=self.temperature,
                max_completion_tokens=max_tokens,
                **kwargs
            )
            content = response.choices[0].message.content
            if content is None:
                logger.warning(f"[LLM] Model returned None content. finish_reason={response.choices[0].finish_reason}")
                return ""
            return content.strip()
        except Exception as e:
            logger.error(f"LLM Prediction failed: {e}")
            raise

    async def predict_messages(self, messages: List[Any]) -> Any:
        """
        Helper for structured chat messages.
        Adapts LangChain-style message objects to OpenAI dictionary format.
        Used by: comparison_agent.py
        """
        formatted_messages = []
        
        # Convert incoming messages to standard OpenAI format
        for msg in messages:
            if hasattr(msg, 'content') and hasattr(msg, 'type'):
                # Handle LangChain objects (HumanMessage, SystemMessage, etc.)
                role = "user"
                if msg.type == "system":
                    role = "system"
                elif msg.type == "ai":
                    role = "assistant"
                formatted_messages.append({"role": role, "content": msg.content})
            elif isinstance(msg, dict):
                # Handle standard dicts
                formatted_messages.append(msg)
            else:
                # Fallback for strings
                formatted_messages.append({"role": "user", "content": str(msg)})

        try:
            response = await self.client.chat.completions.create(
                model=self.deployment,
                messages=formatted_messages,
                temperature=self.temperature,
                max_completion_tokens=8192,
            )
            
            # Return a simple wrapper object to mimic LangChain's response structure
            # (The agent expects response.content)
            class ResponseWrapper:
                def __init__(self, content):
                    self.content = content
            
            return ResponseWrapper(response.choices[0].message.content.strip())
            
        except Exception as e:
            logger.error(f"LLM Message Prediction failed: {e}")
            raise