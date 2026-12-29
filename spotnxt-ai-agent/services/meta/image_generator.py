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

async def edit_dalle_with_logo_b64(
    prompt: str,
    logo_bytes: bytes,
    logo_filename: str = "logo.png",
    size: str = "1024x1024",
) -> Optional[str]:
    """
    Calls the Azure OpenAI gpt-image-2 /images/edits endpoint.

    Passes the brand logo as a real image file via multipart/form-data so that
    the AI uses it as a direct visual reference when generating the full ad creative.

    Returns base64-encoded result image string, or None on failure.

    Azure API version required: 2025-04-01-preview
    Content-Type must be multipart/form-data (NOT application/json)
    Field name must be 'image[]' (with square brackets)
    """
    import httpx

    endpoint        = os.getenv("AZURE_OPENAI_IMAGE_ENDPOINT")
    deployment_name = os.getenv("AZURE_OPENAI_IMAGE_DEPLOYMENT", "gpt-image-2")
    api_key         = os.getenv("AZURE_OPENAI_IMAGE_KEY")
    api_version     = "2025-04-01-preview"

    if not endpoint or not api_key:
        log.error("[DALL-E EDIT] Missing AZURE_OPENAI_IMAGE_ENDPOINT or AZURE_OPENAI_IMAGE_KEY.")
        return None

    # The AZURE_OPENAI_IMAGE_ENDPOINT is the Azure AI services unified endpoint:
    #   e.g. https://<resource>.services.ai.azure.com/openai/v1
    # The edit path is simply /images/edits appended — do NOT add /openai/deployments/...
    # because that prefix is already baked into the base URL.
    # Correct: https://<resource>.services.ai.azure.com/openai/v1/images/edits
    # Wrong:   https://<resource>.services.ai.azure.com/openai/v1/openai/deployments/.../images/edits
    base = endpoint.rstrip("/")
    edit_url = f"{base}/images/edits"

    log.info(f"[DALL-E EDIT] Edit URL: {edit_url}")

    # Determine MIME type from filename extension
    mime_type = "image/png"
    if logo_filename.lower().endswith(".jpg") or logo_filename.lower().endswith(".jpeg"):
        mime_type = "image/jpeg"

    log.info(f"[DALL-E EDIT] Sending logo + prompt to gpt-image-2 edits. Prompt: '{prompt[:80]}...'")

    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            response = await client.post(
                edit_url,
                # Azure AI services unified endpoint uses Bearer token auth
                headers={"Authorization": f"Bearer {api_key}"},
                data={
                    "model":  deployment_name,   # Required: tells the endpoint which deployment to use
                    "prompt": prompt,
                    "n":      "1",
                    "size":   size,
                },
                files={
                    "image[]": (logo_filename, logo_bytes, mime_type),
                },
            )


        if response.status_code != 200:
            log.error(
                f"[DALL-E EDIT] Edit API returned {response.status_code}: {response.text[:300]}"
            )
            return None

        result = response.json()
        b64 = result.get("data", [{}])[0].get("b64_json")
        if not b64:
            log.error(f"[DALL-E EDIT] No b64_json in response. Keys: {result.keys()}")
            return None

        log.info("[DALL-E EDIT] ✅ Brand creative generated successfully via image edit.")
        return b64

    except Exception as e:
        log.error(f"[DALL-E EDIT] Unexpected error: {e}")
        return None


async def analyze_image_vision(base64_image: str) -> Optional[str]:

    """
    Analyzes an image using Azure OpenAI's GPT-4o Vision deployment and returns a highly detailed
    visual description. This description is used to instruct DALL-E to recreate the scene natively.
    """
    from openai import AsyncOpenAI
    from azure.identity import DefaultAzureCredential, get_bearer_token_provider

    endpoint = os.getenv("AZURE_OPENAI_VISION_ENDPOINT")
    deployment_name = os.getenv("AZURE_OPENAI_VISION_DEPLOYMENT", "gpt-4o")
    api_key = os.getenv("AZURE_OPENAI_VISION_KEY")

    if not endpoint:
        log.error("[VISION] Missing AZURE_OPENAI_VISION_ENDPOINT in environment.")
        return None

    try:
        if api_key:
            client = AsyncOpenAI(
                base_url=endpoint,
                api_key=api_key
            )
        else:
            token_provider = get_bearer_token_provider(DefaultAzureCredential(), "https://ai.azure.com/.default")
            client = AsyncOpenAI(
                base_url=endpoint,
                api_key=token_provider
            )

        log.info(f"[VISION] Analyzing uploaded image with {deployment_name}...")
        
        # Strip potential data URL prefix if present
        if base64_image.startswith("data:image"):
            base64_image = base64_image.split(",")[1]

        prompt = (
            "You are an expert visual describer. Describe the main subject of this image in excruciating detail—"
            "focusing on colors, shapes, exact text, and lighting—so an image generator can recreate its elements "
            "as accurately as possible in a new scene. Do not describe the background, only the main subject or logo."
        )

        response = await client.chat.completions.create(
            model=deployment_name,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:image/png;base64,{base64_image}"
                            }
                        }
                    ]
                }
            ],
        )

        description = response.choices[0].message.content
        log.info(f"[VISION] Successfully extracted visual description: {description[:100]}...")
        return description

    except Exception as e:
        log.error(f"[VISION] Unexpected error during image analysis: {e}")
        return None

async def validate_creative_vision(
    base64_image: str,
    brand_profile: dict,
    ad_context: Optional[dict] = None,
    previous_variant_b64: Optional[str] = None,
    is_custom_prompt: bool = False,
) -> tuple[bool, str, dict]:
    """
    Full GPT-4o Vision Intelligence Pipeline.
    Runs quality checks on a generated creative and returns:
      - (is_valid: bool, fix_feedback: str, audit_report: dict)

    If is_custom_prompt is True, it ONLY checks for brand name and logo visibility.
    Otherwise, it runs 8 quality checks:
      1. Text Readability Audit
      2. Emotion-Funnel Match (Cold/Warm/Hot)
      3. Hook Strength Score (scroll-stop potential)
      4. CTA Visibility Check
      5. Message-Visual Alignment
      6. Information Density Audit
      7. A/B Variant Differentiation (if previous_variant_b64 provided)
      8. Contact Info Placement (if brand has contact_info)
    """
    from openai import AsyncOpenAI
    from azure.identity import DefaultAzureCredential, get_bearer_token_provider

    endpoint        = os.getenv("AZURE_OPENAI_VISION_ENDPOINT")
    deployment_name = os.getenv("AZURE_OPENAI_VISION_DEPLOYMENT", "gpt-4o")
    api_key         = os.getenv("AZURE_OPENAI_VISION_KEY")

    if not endpoint:
        log.error("[VISION AUDIT] Missing AZURE_OPENAI_VISION_ENDPOINT.")
        return True, "PASS", {}

    # Strip data URL prefix if present
    if base64_image.startswith("data:image"):
        base64_image = base64_image.split(",")[1]

    brand_name   = brand_profile.get("name", "the brand")
    colors       = brand_profile.get("colors", [])
    color_str    = ", ".join(colors) if colors else "brand primary colors"
    contact_info = brand_profile.get("contact_info", "")
    funnel_stage = (ad_context or {}).get("funnel_stage", "COLD").upper()
    hook_text    = (ad_context or {}).get("hook", "")
    ad_copy      = (ad_context or {}).get("ad_copy", "")
    cta          = (ad_context or {}).get("cta", "")

    # Build the multi-check prompt
    if is_custom_prompt:
        checks_prompt = f"""You are an elite Meta Ads Creative Director and Quality Assurance specialist.
Audit this AI-generated ad creative for the brand '{brand_name}'.
Because this image was generated using a custom user prompt, you MUST ONLY audit it for brand representation.
Return ONLY a valid JSON object — no markdown, no explanation.

CONTEXT:
- Brand: {brand_name}
- Brand Colors: {color_str}

AUDIT CHECKS (score 1-10, 1=very bad, 10=perfect):
1. BRAND_REPRESENTATION: Is the brand name '{brand_name}' and its logo (if applicable) clearly visible, legible, and well-integrated into the creative? Score 1 if the brand name/logo is entirely missing, garbled, or completely unreadable. Score 10 if it's perfectly showcased.

Return this exact JSON:
{{
  "scores": {{
    "brand_representation": <1-10>
  }},
  "overall_score": <brand_representation score, rounded to 1 decimal>,
  "failing_checks": ["<list 'brand_representation' if it scored below 6>"],
  "top_issues": "<concise sentence describing if brand/logo is missing or garbled>",
  "fix_instruction": "<one direct instruction to fix the brand/logo visibility>",
  "verdict": "<PASS if overall_score >= 7.0, else FAIL>"
}}"""
    else:
        checks_prompt = f"""You are an elite Meta Ads Creative Director and Quality Assurance specialist.
Audit this AI-generated ad creative for the brand '{brand_name}' using the following 8 checks.
Return ONLY a valid JSON object — no markdown, no explanation.

CONTEXT:
- Brand: {brand_name}
- Brand Colors: {color_str}
- Funnel Stage: {funnel_stage}
- Expected Hook Text: "{hook_text}"
- Expected Ad Copy: "{ad_copy}"
- Expected CTA: "{cta}"
- Contact Info to Show: "{contact_info}"

AUDIT CHECKS (score each 1-10, 1=very bad, 10=perfect):

1. TEXT_READABILITY: Are all text overlays sharp, legible, and readable on a mobile screen? Check for blurry text, low contrast, or text cut off at edges.

2. PRODUCT_VISIBILITY: If the ad is supposed to feature a specific product (like a shoe, clothing, etc.), is the product clearly visible and seamlessly integrated into the scene? Score 1 if the product is entirely missing or just an empty pedestal. Score 10 if it's perfectly showcased.

2. EMOTION_FUNNEL_MATCH: Does the VISUAL MOOD match the funnel stage?
   - COLD = curiosity, intrigue, subtle tension (blues, teals, dark moody)
   - WARM = desire, aspiration, warmth (oranges, purples, vibrant)
   - HOT = urgency, intensity, action (reds, neons, high contrast)
   Score based on how well the visual emotion matches {funnel_stage}.

3. HOOK_STRENGTH: Would this image make someone STOP scrolling within 1.5 seconds? Consider: bold visual tension, unexpected element, strong contrast, pattern interrupt.

4. CTA_VISIBILITY: Is the Call-to-Action (button/text/badge) clearly visible, well-placed, and compelling? Score 1 if no CTA is visible.

5. MESSAGE_VISUAL_ALIGNMENT: Does the visual content actually support and reinforce the expected hook "{hook_text}" and the ad copy "{ad_copy}"? Or is the image generic and unrelated?

6. INFORMATION_DENSITY: Does the creative show useful, readable product/service information (e.g., feature callouts, workflow steps, benefit badges, stats)? Score 1 if it's just abstract visuals with no substance. Score 10 if it clearly communicates value.

7. AB_DIFFERENTIATION: {"Assess how visually distinct this creative is from a typical ad in this industry. Score 10 if highly unique and ownable, 1 if generic." if not previous_variant_b64 else "Compare to the previous variant — is this creative visually and compositionally different enough to test as a separate A/B variant? Score 1 if nearly identical."}

8. CONTACT_INFO_PLACEMENT: {"N/A — no contact info required. Score: 10" if not contact_info else f"Is '{contact_info}' clearly visible, legible, and placed at the bottom of the creative? Score 1 if missing or unreadable."}

Return this exact JSON:
{{
  "scores": {{
    "text_readability": <1-10>,
    "product_visibility": <1-10>,
    "emotion_funnel_match": <1-10>,
    "hook_strength": <1-10>,
    "cta_visibility": <1-10>,
    "message_visual_alignment": <1-10>,
    "information_density": <1-10>,
    "ab_differentiation": <1-10>,
    "contact_info_placement": <1-10>
  }},
  "overall_score": <average of above scores, rounded to 1 decimal>,
  "failing_checks": ["<list of check names that scored below 6>"],
  "top_issues": "<one concise sentence describing the most critical problems found>",
  "fix_instruction": "<one direct, actionable instruction to pass to the AI image generator to fix the most critical issues. Be specific about what to change visually.>",
  "verdict": "<PASS if overall_score >= 7.0, else FAIL>"
}}"""

    try:
        if api_key:
            client = AsyncOpenAI(base_url=endpoint, api_key=api_key)
        else:
            token_provider = get_bearer_token_provider(DefaultAzureCredential(), "https://ai.azure.com/.default")
            client = AsyncOpenAI(base_url=endpoint, api_key=token_provider)

        log.info(f"[VISION AUDIT] Running 8-check GPT-4o audit for brand '{brand_name}' (stage: {funnel_stage})...")

        # Build message content — include previous variant if A/B check needed
        content_blocks = [{"type": "text", "text": checks_prompt}]
        content_blocks.append({
            "type": "image_url",
            "image_url": {"url": f"data:image/png;base64,{base64_image}"}
        })
        if previous_variant_b64:
            prev_clean = previous_variant_b64.split(",")[1] if previous_variant_b64.startswith("data:image") else previous_variant_b64
            content_blocks.append({"type": "text", "text": "Previous variant for A/B comparison:"})
            content_blocks.append({
                "type": "image_url",
                "image_url": {"url": f"data:image/png;base64,{prev_clean}"}
            })

        response = await client.chat.completions.create(
            model=deployment_name,
            messages=[{"role": "user", "content": content_blocks}],
            max_tokens=600,
        )

        raw = response.choices[0].message.content.strip()
        # Clean JSON fences if any
        import re
        raw = re.sub(r"```(?:json)?", "", raw).strip().strip("`").strip()

        import json
        audit = json.loads(raw)
        scores  = audit.get("scores", {})
        verdict = audit.get("verdict", "FAIL").upper()
        fix_msg = audit.get("fix_instruction", "Improve overall visual quality.")
        issues  = audit.get("top_issues", "")
        failing = audit.get("failing_checks", [])
        overall = audit.get("overall_score", 0)

        log.info(
            f"[VISION AUDIT] ✅ Audit complete | Overall: {overall}/10 | Verdict: {verdict}\n"
            f"  Scores: {scores}\n"
            f"  Failing: {failing}\n"
            f"  Issues: {issues}"
        )

        is_valid = verdict == "PASS"
        return is_valid, fix_msg, audit

    except Exception as e:
        log.error(f"[VISION AUDIT] Unexpected error: {e}")
        return True, "PASS", {}  # Fail open — never block generation on vision API failure




async def generate_flux_image(prompt: str, input_image_b64: Optional[str] = None, width: int = 1024, height: int = 1024) -> Optional[str]:
    """
    Generates an image using Azure Black Forest Labs FLUX.2-pro endpoint.
    If input_image_b64 is provided, it acts as a reference/base image for the AI to composite onto.
    """
    import httpx

    endpoint = os.getenv("AZURE_FLUX_ENDPOINT")
    api_key = os.getenv("AZURE_OPENAI_KEY") # Usually shares the AI Foundry key

    if not endpoint or not api_key:
        log.error("[FLUX] Missing AZURE_FLUX_ENDPOINT or AZURE_OPENAI_KEY.")
        return None

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Accept": "application/json"
    }

    # Standard MaaS/BFL payload structure
    payload = {
        "model": "flux-2-pro",  # Required by Azure MaaS
        "prompt": prompt,
        "response_format": "b64_json"
    }
    
    # Adding input_image enables multi-reference / image-to-image on supported BFL models
    if input_image_b64:
        # Strip data URL prefix if present
        if input_image_b64.startswith("data:image"):
            input_image_b64 = input_image_b64.split(",")[1]
        payload["input_image"] = input_image_b64
        log.info("[FLUX] Injected Base64 image directly into FLUX request payload.")

    try:
        async with httpx.AsyncClient() as client:
            log.info(f"[FLUX] Sending request to FLUX.2-pro...")
            resp = await client.post(endpoint, json=payload, headers=headers, timeout=120.0)
            
            if resp.status_code == 200:
                data = resp.json()
                # Azure OpenAI format
                if "data" in data and len(data["data"]) > 0 and "b64_json" in data["data"][0]:
                    log.info("[FLUX] ✅ Image generated successfully.")
                    return data["data"][0]["b64_json"]
                # Alternative BFL formats
                elif "output_image" in data:
                    log.info("[FLUX] ✅ Image generated successfully.")
                    return data["output_image"]
                elif "images" in data:
                    log.info("[FLUX] ✅ Image generated successfully.")
                    return data["images"][0]
                else:
                    log.error(f"[FLUX] Unknown response structure keys: {data.keys()}")
                    return None
            else:
                log.error(f"[FLUX] Generation failed with status {resp.status_code}: {resp.text}")
                return None
    except Exception as e:
        log.error(f"[FLUX] Unexpected error during generation: {e}")
        return None
