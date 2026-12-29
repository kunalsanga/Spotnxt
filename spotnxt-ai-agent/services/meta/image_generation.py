# services/meta/image_generation.py
import base64
import logging
import os
from typing import Optional

import httpx
from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger("image_generation")

AZURE_FLUX_ENDPOINT = os.getenv("AZURE_FLUX_ENDPOINT")
AZURE_FLUX_KEY = os.getenv("AZURE_OPENAI_KEY")

async def generate_flux_image(prompt: str) -> Optional[bytes]:
    """
    Generate an image using Azure-hosted Flux.2-pro model.
    Returns the raw image bytes if successful, None otherwise.
    """
    if not AZURE_FLUX_ENDPOINT or not AZURE_FLUX_KEY:
        log.error("[FLUX] Missing Azure Flux configuration in .env")
        return None

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {AZURE_FLUX_KEY}"
    }

    payload = {
        "prompt": prompt,
        "width": 1024,
        "height": 1024,
        "n": 1,
        "model": "FLUX.2-pro"
    }

    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            log.info(f"[FLUX] Generating image for prompt: {prompt[:50]}...")
            response = await client.post(AZURE_FLUX_ENDPOINT, json=payload, headers=headers)
            response.raise_for_status()

            data = response.json()
            # Azure Flux returns base64 in data[0].b64_json per the user's cURL screenshot
            # Wait, let me check the screenshot again.
            # curl ... | jq -r '.data[0].b64_json' | base64 --decode > generated_image.png
            
            b64_data = data.get("data", [{}])[0].get("b64_json")
            if not b64_data:
                log.error(f"[FLUX] No image data found in response: {data}")
                return None

            return base64.b64decode(b64_data)

    except httpx.HTTPStatusError as e:
        log.error(f"[FLUX] API error ({e.response.status_code}): {e.response.text}")
        return None
    except Exception as e:
        log.error(f"[FLUX] Unexpected error during image generation: {e}")
        return None
