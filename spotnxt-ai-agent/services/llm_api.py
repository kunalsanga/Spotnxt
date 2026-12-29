# services/llm_api.py
import json
import re
import logging
import os
import httpx
from typing import Dict, Any, Optional, Literal, Type, List, Union

from pydantic import BaseModel, ValidationError
import tenacity
from openai import AsyncAzureOpenAI, AsyncOpenAI, APIConnectionError
from azure.identity import DefaultAzureCredential, get_bearer_token_provider

from agents.config import agent_config

logger = logging.getLogger(__name__)

# ==============================================================================
# 1. INITIALIZE CLIENTS
# ==============================================================================
# ==============================================================================
# 1. INITIALIZE CLIENTS
# ==============================================================================
fast_client: Optional[AsyncAzureOpenAI] = None
powerful_client: Optional[Union[AsyncAzureOpenAI, AsyncOpenAI]] = None
embed_client: Optional[AsyncAzureOpenAI] = None

if agent_config:
    # --- A. Initialize FAST Client (Chat / Nano) ---
    try:
        # Check for new specific variables first, fallback to legacy if needed (though we expect new vars now)
        fast_endpoint = agent_config.AZURE_OPENAI_ENDPOINT_FAST or agent_config.AZURE_OPENAI_ENDPOINT
        fast_key = agent_config.AZURE_OPENAI_KEY_FAST or agent_config.AZURE_OPENAI_KEY
        
        if fast_key and fast_endpoint:
            fast_client = AsyncAzureOpenAI(
                api_key=fast_key,
                api_version=agent_config.AZURE_API_VERSION,
                azure_endpoint=fast_endpoint
            )
            logger.info("✅ Azure FAST Client initialized.")
        else:
            logger.error("FAST Client skipped: Missing keys/endpoint.")
    except Exception as e:
        logger.critical(f"Failed to initialize Azure FAST Client: {e}", exc_info=True)

    # --- B. Initialize POWERFUL Client (Deep Reasoning / Mini) ---
    try:
        powerful_endpoint = agent_config.AZURE_OPENAI_ENDPOINT_POWERFUL or agent_config.AZURE_OPENAI_ENDPOINT
        powerful_key = agent_config.AZURE_OPENAI_KEY_POWERFUL or agent_config.AZURE_OPENAI_KEY
        # Use specific version for powerful if available, else default
        powerful_version = agent_config.AZURE_API_VERSION_POWERFUL or agent_config.AZURE_API_VERSION

        if agent_config.USE_AZURE_AD_AUTH_POWERFUL:
            # New format for Foundry/O3/GPT-5.5 style endpoints requiring Azure AD
            token_provider = get_bearer_token_provider(DefaultAzureCredential(), "https://ai.azure.com/.default")
            powerful_client = AsyncOpenAI(
                base_url=powerful_endpoint,
                api_key=token_provider
            )
            logger.info("✅ Azure POWERFUL Client initialized with Azure AD Auth.")
        elif powerful_key and powerful_endpoint:
            powerful_client = AsyncAzureOpenAI(
                api_key=powerful_key,
                api_version=powerful_version,
                azure_endpoint=powerful_endpoint
            )
            logger.info("✅ Azure POWERFUL Client initialized with API Key.")
        else:
            logger.error("POWERFUL Client skipped: Missing keys/endpoint.")
    except Exception as e:
        logger.critical(f"Failed to initialize Azure POWERFUL Client: {e}", exc_info=True)

    # --- C. Initialize EMBEDDING Client (Memory) ---
    try:
        if agent_config.AZURE_OPENAI_EMBED_KEY:
            embed_client = AsyncAzureOpenAI(
                api_key=agent_config.AZURE_OPENAI_EMBED_KEY,
                api_version=agent_config.AZURE_OPENAI_EMBED_API_VERSION,
                azure_endpoint=agent_config.AZURE_OPENAI_EMBED_ENDPOINT
            )
            logger.info("✅ Azure Embedding Client initialized.")
        else:
            logger.warning("⚠️ Embedding Client skipped: Missing AZURE_OPENAI_EMBED_KEY. Memory features disabled.")
    except Exception as e:
        logger.critical(f"Failed to initialize Azure Embedding Client: {e}", exc_info=True)
else:
    logger.critical("agent_config is None. LLM services cannot be initialized.")


# ==============================================================================
# 2. CHAT FUNCTIONS
# ==============================================================================

def get_model_temperature(model_type: Literal['fast', 'powerful']) -> float:
    """
    Determines the appropriate temperature.
    GPT-5 Nano ('fast') requires temperature=1 (default).
    GPT-4o ('powerful') can handle custom low temps (0.2).
    """
def get_model_temperature(model_type: Literal['fast', 'powerful']) -> float:
    """
    Determines the appropriate temperature.
    GPT-5 Nano ('fast') requires temperature=1 (default).
    GPT-5 Mini ('powerful') likely also requires temperature=1 if it is a reasoning model.
    """
    # For now, enforce 1.0 for both to ensure compatibility with reasoning/preview models
    return 1.0
    
    # if model_type == 'fast':
    #     return 1.0
    # return agent_config.LLM_TEMPERATURE if agent_config else 0.4

def resolve_model_backend(user_tier: Optional[str], user_currency: Optional[str], model_type: str) -> str:
    """
    Returns the target backend: 'fast', 'powerful', or 'claude'.
    """
    tier = user_tier or "STARTER"
    currency = user_currency or "INR"

    if model_type == 'fast':
        return 'fast'

    # If powerful requested:
    if currency == 'USD':
        if tier == "STARTER": return "powerful"
        if tier in ["GROWTH", "ENTERPRISE", "SCALE PRO"]: return "claude"
    else: # INR
        if tier == "STARTER": return "fast"
        if tier == "GROWTH": return "powerful"
        if tier in ["ENTERPRISE", "SCALE PRO"]: return "claude"
        
    return "fast"

async def _call_claude(
    prompt: str, 
    system_prompt: str = "",
    image_b64: Optional[str] = None,
    temperature: float = 1.0,
    tools: Optional[List[Dict[str, Any]]] = None
) -> Optional[str]:
    token = os.environ.get("AWS_BEARER_TOKEN_BEDROCK")
    if not token:
        logger.error("Missing AWS_BEARER_TOKEN_BEDROCK for Claude.")
        return None

    url = "https://bedrock-runtime.us-east-1.amazonaws.com/model/us.anthropic.claude-sonnet-4-6/invoke"
    
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json"
    }

    content = []
    if image_b64:
        content.append({
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": "image/jpeg",
                "data": image_b64
            }
        })
    content.append({"type": "text", "text": prompt})
    
    payload = {
        "anthropic_version": "bedrock-2023-05-31",
        "max_tokens": 8192,
        "temperature": temperature,
        "system": system_prompt,
        "messages": [{"role": "user", "content": content}]
    }

    if tools:
        # Convert OpenAI tool format to Anthropic tool format
        anthropic_tools = []
        for t in tools:
            anthropic_tools.append({
                "name": t["function"]["name"],
                "description": t["function"]["description"],
                "input_schema": t["function"]["parameters"]
            })
        payload["tools"] = anthropic_tools
        if len(anthropic_tools) == 1:
            payload["tool_choice"] = {"type": "tool", "name": anthropic_tools[0]["name"]}

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.post(url, headers=headers, json=payload, timeout=60.0)
            resp.raise_for_status()
            data = resp.json()
            
            if tools and "content" in data:
                for block in data["content"]:
                    if block.get("type") == "tool_use":
                        return json.dumps(block.get("input", {}))
            
            if "content" in data and len(data["content"]) > 0:
                return data["content"][0]["text"]
            return None
    except Exception as e:
        logger.error(f"Bedrock Claude failed: {e}", exc_info=True)
        return None

async def call_llm(
    prompt: str, model_type: Literal['fast', 'powerful'], is_json: bool = False,
    system_prompt_override: Optional[str] = None,
    image_b64: Optional[str] = None,
    user_tier: Optional[str] = None,
    user_currency: Optional[str] = None
) -> Optional[str]:
    """
    Standard LLM call for non-structured text or simple JSON.
    Selects the appropriate client based on model_type, tier, and currency.
    """
    if not agent_config:
        logger.error("Cannot call LLM: agent_config is not configured.")
        return None
        
    resolved_backend = resolve_model_backend(user_tier, user_currency, model_type)
    logger.info(f"[LLM_ROUTING] Tier: {user_tier}, Currency: {user_currency}, Requested: {model_type} -> Resolved: {resolved_backend}")

    system_prompt = system_prompt_override or agent_config.SYSTEM_PROMPT
    
    if user_tier == "STARTER":
        system_prompt += "\nNote: Be concise, fast, and direct."
    elif user_tier in ["GROWTH", "ENTERPRISE"] and model_type == "powerful":
        system_prompt += "\nNote: Provide deep, enterprise-grade strategic analysis."

    current_temperature = get_model_temperature(model_type)

    if resolved_backend == 'claude':
        return await _call_claude(
            prompt=prompt,
            system_prompt=system_prompt,
            image_b64=image_b64,
            temperature=current_temperature
        )

    client = None
    model_deployment_name = None

    if resolved_backend == 'fast':
        client = fast_client
        model_deployment_name = agent_config.AZURE_FAST_MODEL_DEPLOYMENT
    else:
        client = powerful_client
        model_deployment_name = agent_config.AZURE_POWERFUL_MODEL_DEPLOYMENT
    
    if not client:
        logger.error(f"Cannot call LLM: Client for '{resolved_backend}' is not initialized.")
        return None

    @tenacity.retry(
        wait=tenacity.wait_exponential(multiplier=1, min=1, max=10),
        stop=tenacity.stop_after_attempt(3),
        retry=tenacity.retry_if_exception_type(APIConnectionError),
        reraise=True,
        before_sleep=lambda retry_state: logger.warning(f"Retrying LLM call ({model_type}) due to connection error: {retry_state.outcome.exception()}")
    )
    async def _execute_with_retry():
        if image_b64:
            user_content = [
                {"type": "text", "text": prompt},
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}
                }
            ]
        else:
            user_content = prompt

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content}
        ]

        # FIX: response_format=json_object is incompatible with vision (image_b64)
        # and unsupported by some model versions (gpt-5-nano, preview models).
        # Only use it when safe: no image AND explicitly requested.
        response_format = {"type": "json_object"} if (is_json and not image_b64) else None

        return await client.chat.completions.create(
            model=model_deployment_name,
            messages=messages,
            **(({"response_format": response_format}) if response_format else {}),
            temperature=current_temperature,
            max_completion_tokens=8192,
        )

    try:
        response = await _execute_with_retry()
        content = response.choices[0].message.content
        # Some models return None content on refusal / safety filters
        if not content:
            logger.warning(f"[LLM] {model_type} returned empty content (finish_reason={response.choices[0].finish_reason})")
            return None
        return content
    except Exception as e:
        error_str = str(e)
        # If the model doesn't support response_format=json_object, retry without it
        if is_json and "response_format" in error_str or "json_object" in error_str or "unsupported" in error_str.lower():
            logger.warning(f"[LLM] {model_type} doesn't support json_object mode, retrying as plain text: {e}")
            try:
                messages_plain = [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": prompt}
                ]
                response = await client.chat.completions.create(
                    model=model_deployment_name,
                    messages=messages_plain,
                    temperature=current_temperature,
                    max_completion_tokens=8192,
                )
                return response.choices[0].message.content
            except Exception as e2:
                logger.error(f"[LLM] Plain-text fallback also failed ({model_type}): {e2}", exc_info=True)
                return None
        logger.error(f"Azure OpenAI Chat API call failed ({model_type}): {e}", exc_info=True)
        return None

async def call_llm_str(
    prompt: str, 
    model_type: Literal['fast', 'powerful'] = 'fast', 
    user_tier: Optional[str] = None,
    user_currency: Optional[str] = None
) -> str:
    """Wrapper alias for call_llm returning a safe string."""
    result = await call_llm(prompt, model_type=model_type, is_json=False, user_tier=user_tier, user_currency=user_currency)
    return result or "I apologize, but I could not generate a text response."

async def call_llm_for_json(
    prompt: str,
    model_type: Literal['fast', 'powerful'] = 'fast',
    user_tier: Optional[str] = None,
    user_currency: Optional[str] = None
) -> Optional[Dict[str, Any]]:
    """Helper that parses JSON response with robust cleanup."""
    response_str = await call_llm(prompt, model_type, is_json=True, user_tier=user_tier, user_currency=user_currency)
    if not response_str or not response_str.strip():
        logger.error(f"[LLM] call_llm_for_json: model '{model_type}' returned empty response.")
        return None

    # Strip markdown fences
    cleaned = re.sub(r"```(?:json)?", "", response_str).strip().strip("`").strip()

    # Find the outermost { ... } block (handles leading explanation text)
    start = cleaned.find("{")
    if start != -1:
        depth = 0
        for i, ch in enumerate(cleaned[start:], start=start):
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    cleaned = cleaned[start: i + 1]
                    break

    try:
        parsed = json.loads(cleaned)
        # Treat a completely empty dict as a failure — the LLM gave us nothing useful
        if not parsed:
            logger.error(f"[LLM] call_llm_for_json: model returned empty JSON object {{}}. Raw: {response_str[:200]}")
            return None
        return parsed
    except json.JSONDecodeError:
        logger.error(f"[LLM] Failed to parse JSON from LLM response: {response_str[:300]}", exc_info=True)
        return None

async def call_llm_with_structured_output(
    prompt: str,
    response_model: Type[BaseModel],
    model_type: Literal['fast', 'powerful'] = 'fast',
    user_tier: Optional[str] = None,
    user_currency: Optional[str] = None
) -> Optional[BaseModel]:
    """Calls Azure OpenAI or Claude with structured outputs (Pydantic)."""
    if not agent_config:
        logger.critical("Cannot call LLM (structured): Agent config not loaded.")
        return None

    resolved_backend = resolve_model_backend(user_tier, user_currency, model_type)
    current_temperature = get_model_temperature(model_type)

    tool_name = f"extract_{response_model.__name__.lower()}"
    tool_schema = {
        "type": "function",
        "function": {
            "name": tool_name,
            "description": f"Extracts information matching the '{response_model.__name__}' schema.",
            "parameters": response_model.model_json_schema()
        }
    }

    if resolved_backend == 'claude':
        response_str = await _call_claude(
            prompt=prompt,
            system_prompt="You are a world-class AI assistant that always provides structured output according to the user's requested schema.",
            temperature=current_temperature,
            tools=[tool_schema]
        )
        if not response_str:
            return None
        try:
            return response_model.model_validate_json(response_str)
        except Exception as e:
            logger.error(f"Claude Structured Output parse failed: {e}", exc_info=True)
            return None

    client = None
    model_deployment_name = None

    if resolved_backend == 'fast':
        client = fast_client
        model_deployment_name = agent_config.AZURE_FAST_MODEL_DEPLOYMENT
    else:
        client = powerful_client
        model_deployment_name = agent_config.AZURE_POWERFUL_MODEL_DEPLOYMENT

    if not client:
        logger.critical(f"Cannot call LLM (structured): Client for '{resolved_backend}' is not configured.")
        return None

    @tenacity.retry(
        wait=tenacity.wait_exponential(multiplier=1, min=1, max=10),
        stop=tenacity.stop_after_attempt(3),
        retry=tenacity.retry_if_exception_type(APIConnectionError),
        reraise=True,
        before_sleep=lambda retry_state: logger.warning(f"Retrying structured LLM call ({model_type}) due to connection error: {retry_state.outcome.exception()}")
    )
    async def _execute_structured_with_retry():
        tool_name = f"extract_{response_model.__name__.lower()}"
        tool_schema = {
            "type": "function",
            "function": {
                "name": tool_name,
                "description": f"Extracts information matching the '{response_model.__name__}' schema.",
                "parameters": response_model.model_json_schema()
            }
        }

        return await client.chat.completions.create(
            model=model_deployment_name,
            messages=[
                {"role": "system", "content": "You are a world-class AI assistant that always provides structured output according to the user's requested schema."},
                {"role": "user", "content": prompt},
            ],
            tools=[tool_schema],
            tool_choice={"type": "function", "function": {"name": tool_name}},
            temperature=current_temperature 
        )

    try:
        response = await _execute_structured_with_retry()

        message = response.choices[0].message
        if not message.tool_calls:
            logger.error("LLM response did not contain the expected tool call.")
            return None

        tool_call = message.tool_calls[0]
        arguments = tool_call.function.arguments
        
        if isinstance(arguments, str):
            return response_model.model_validate_json(arguments)
        elif isinstance(arguments, dict):
            return response_model.model_validate(arguments)
        else:
            raise TypeError(f"Unexpected type for LLM arguments: {type(arguments)}")

    except Exception as e:
        logger.error(f"Structured Output API call failed: {e}", exc_info=True)
        return None

# ==============================================================================
# 3. EMBEDDING FUNCTIONS (NEW)
# ==============================================================================

async def get_embedding(text: str) -> Optional[List[float]]:
    """
    Generates a vector embedding using the dedicated Azure Embedding Resource.
    """
    if not embed_client:
        logger.error("Cannot generate embedding: Embed Client is not configured.")
        return None

    try:
        # Clean text to avoid token limits or formatting issues
        clean_text = text.replace("\n", " ")
        
        # Ensure deployment name is set
        model_name = agent_config.AZURE_OPENAI_EMBED_DEPLOYMENT_NAME
        
        response = await embed_client.embeddings.create(
            input=clean_text,
            model=model_name
        )
        return response.data[0].embedding
        
    except Exception as e:
        logger.error(f"Failed to generate embedding: {e}", exc_info=True)
        return None