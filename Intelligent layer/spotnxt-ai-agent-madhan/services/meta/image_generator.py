import os
import logging
import mimetypes
import base64
import asyncio
from typing import Optional

from google import genai
from google.genai import types

log = logging.getLogger(__name__)


class ImageGenerationError(Exception):
    pass


# ── Model config ────────────────────────────────────────────────────────────
_MODEL = "gemini-3.1-flash-image-preview"


async def generate_gemini_image_b64(
    prompt: str,
    width: int = 1024,
    height: int = 1024,
) -> Optional[str]:
    """
    Generate an image using Gemini 3.1 Flash Image Preview.
    Returns base64-encoded image string, or None on failure.

    Auth: GEMINI_API_KEY environment variable.
    """

    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        log.error("[GEMINI] Missing GEMINI_API_KEY in environment.")
        return None

    log.info(f"[GEMINI] Sending image generation request... Prompt: '{prompt[:60]}...'")

    # Derive aspect_ratio from dimensions
    if height > width:
        aspect_ratio = "3:4"
    elif width > height:
        aspect_ratio = "4:3"
    else:
        aspect_ratio = "1:1"

    def _call_gemini() -> Optional[str]:
        try:
            client = genai.Client(api_key=api_key)

            contents = [
                types.Content(
                    role="user",
                    parts=[types.Part.from_text(text=prompt)],
                ),
            ]

            config = types.GenerateContentConfig(
                thinking_config=types.ThinkingConfig(
                    thinking_level="MINIMAL",
                ),
                image_config=types.ImageConfig(
                    aspect_ratio=aspect_ratio,
                    image_size="1K",
                ),
                response_modalities=["IMAGE", "TEXT"],
            )

            for chunk in client.models.generate_content_stream(
                model=_MODEL,
                contents=contents,
                config=config,
            ):
                if not chunk.parts:
                    continue

                part = chunk.parts[0]

                # Return first image found
                if part.inline_data and part.inline_data.data:
                    log.info("[GEMINI] ✅ Image generated successfully.")
                    return base64.b64encode(part.inline_data.data).decode("utf-8")

            log.error("[GEMINI] No image in response.")
            return None

        except Exception as e:
            log.error(f"[GEMINI] Unexpected error: {e}")
            return None

    # Run blocking SDK call in thread pool to avoid blocking the event loop
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _call_gemini)


async def generate_dalle_image_b64(
    prompt: str,
    width: int = 1024,
    height: int = 1024,
) -> Optional[str]:
    """
    Generate an image using Azure OpenAI DALL-E (gpt-image-2).
    Returns base64-encoded image string, or None on failure.
    """
    from openai import AsyncOpenAI
    
    endpoint = os.getenv("AZURE_OPENAI_IMAGE_ENDPOINT")
    deployment_name = os.getenv("AZURE_OPENAI_IMAGE_DEPLOYMENT", "gpt-image-2")
    api_key = os.getenv("AZURE_OPENAI_IMAGE_KEY")

    if not endpoint or not api_key:
        log.error("[DALL-E] Missing AZURE_OPENAI_IMAGE_ENDPOINT or AZURE_OPENAI_IMAGE_KEY in environment.")
        return None

    try:
        # Initialize the Async client
        client = AsyncOpenAI(
            base_url=endpoint,
            api_key=api_key
        )

        log.info(f"[DALL-E] Generating image for prompt: '{prompt[:60]}...'")
        
        # Azure OpenAI DALL-E supports specific sizes. We map arbitrary sizes to 1024x1024 as default.
        response = await client.images.generate(
            model=deployment_name,
            prompt=prompt,
            n=1,
            size="1024x1024"
        )

        log.info("[DALL-E] ✅ Image generated successfully.")
        
        # Check if it returned b64_json directly
        if response.data[0].b64_json:
            return response.data[0].b64_json
        
        # If it returned a URL, fetch the image and encode it to base64
        elif response.data[0].url:
            import httpx
            async with httpx.AsyncClient() as http_client:
                img_resp = await http_client.get(response.data[0].url)
                img_resp.raise_for_status()
                return base64.b64encode(img_resp.content).decode("utf-8")
        
        log.error("[DALL-E] No image data found in response.")
        return None

    except Exception as e:
        log.error(f"[DALL-E] Unexpected error during image generation: {e}")
        return None
