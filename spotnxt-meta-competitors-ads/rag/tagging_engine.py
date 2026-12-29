"""
Step 3 & Step 4: Tagging Pass (LLM / Vision Call) and Structural String Construction.

Sends winning ad copy + creative asset reference to Azure OpenAI / OpenAI model, returning
fixed-enum JSON adhering to Section 2 schema definitions, and builds natural-language embedding text.
"""

import json
import logging
import base64
import httpx
from typing import Dict, Any, Optional, Tuple, List
from pydantic import BaseModel, Field
from openai import AsyncAzureOpenAI

from config import settings

logger = logging.getLogger("rag_tagging")

# Standard Enum Options for Schema Enforcement
HOOK_TYPES = ["Problem-agitation", "curiosity", "social_proof", "direct_offer", "UGC_testimonial"]
EMOTIONAL_ANGLES = ["urgency", "aspiration", "fear_pain_point", "trust_authority"]
OFFER_STRUCTURES = ["discount_percent", "bundle", "free_trial", "limited_time", "BOGO", "direct_value"]
VISUAL_STYLES = ["UGC_talking_head", "studio_product_shot", "lifestyle", "text_overlay"]
PACING_STRUCTURES = ["first_3s_hook", "fast_cut", "demonstration_flow", "static_hold"]
COPY_TONES = ["casual", "formal", "humorous", "regional_language_mix"]
FUNNEL_STAGES = ["TOF", "MOF", "BOF"]


async def fetch_image_as_base64(url: str, timeout: float = 10.0) -> Optional[str]:
    """
    Downloads an image using browser User-Agent headers and converts it to a Base64 Data URL.
    This prevents Azure OpenAI from failing when trying to fetch Meta CDN URLs directly.
    Skips video files (.mp4, .webm) and non-image content types.
    """
    if not url:
        return None

    if url.startswith("data:image/"):
        return url

    if not (url.startswith("http://") or url.startswith("https://")):
        return None

    # Skip video URLs
    url_lower = url.lower()
    if any(ext in url_lower for ext in [".mp4", ".webm", "/video/", "video.f"]):
        logger.info(f"🎥 Asset is a video URL ({url[:60]}...). Skipping Vision image fetch.")
        return None

    try:
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
        }
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            resp = await client.get(url, headers=headers)
            if resp.status_code == 200:
                content_type = resp.headers.get("content-type", "").lower().split(";")[0].strip()
                if not content_type.startswith("image/"):
                    logger.info(f"ℹ️ Media URL content-type is '{content_type}', not an image format. Skipping Vision image fetch.")
                    return None
                b64 = base64.b64encode(resp.content).decode("utf-8")
                return f"data:{content_type};base64,{b64}"
    except Exception as e:
        logger.warning(f"⚠️ Could not download image for Base64 conversion ({url[:60]}...): {e}")

    return None


class AdTaggingOutput(BaseModel):
    hook_type: str = Field(description="One of: Problem-agitation, curiosity, social_proof, direct_offer, UGC_testimonial")
    emotional_angle: str = Field(description="One of: urgency, aspiration, fear_pain_point, trust_authority")
    offer_structure: str = Field(description="One of: discount_percent, bundle, free_trial, limited_time, BOGO, direct_value")
    visual_style: str = Field(description="One of: UGC_talking_head, studio_product_shot, lifestyle, text_overlay")
    pacing_structure: str = Field(description="One of: first_3s_hook, fast_cut, demonstration_flow, static_hold")
    copy_tone: str = Field(description="One of: casual, formal, humorous, regional_language_mix")
    funnel_stage_inference: str = Field(description="One of: TOF, MOF, BOF")


def build_structural_summary(tags: Dict[str, Any], destination_type: str, longevity_tier: str) -> str:
    """
    Step 4: Build short natural-language rendering of tagged structural fields.
    Example: "Problem-agitation hook, UGC_talking_head visual style, urgency emotional angle with limited_time offer, WhatsApp destination, evergreen tier"
    """
    hook = tags.get("hook_type", "Problem-agitation")
    visual = tags.get("visual_style", "UGC_talking_head")
    angle = tags.get("emotional_angle", "urgency")
    offer = tags.get("offer_structure", "direct_value")
    dest = destination_type or "Website"
    tier = longevity_tier or "validated"

    return f"{hook} hook, {visual} visual style, {angle} emotional angle with {offer} offer, {dest} destination, {tier} tier"


def heuristic_fallback_tagging(ad_copy: str, cta_text: str, format_type: str) -> Dict[str, Any]:
    """
    Rule-based fast fallback tagging if LLM vision call is unavailable or fails.
    """
    copy_lower = (ad_copy or "").lower()
    cta_lower = (cta_text or "").lower()

    # Hook type inference
    if any(w in copy_lower for w in ["tired", "stop", "struggling", "hate", "problem", "frustrated"]):
        hook = "Problem-agitation"
    elif any(w in copy_lower for w in ["secret", "why", "how", "hidden", "discover"]):
        hook = "curiosity"
    elif any(w in copy_lower for w in ["review", "rated", "customer", "people love", "stars"]):
        hook = "social_proof"
    elif any(w in copy_lower for w in ["off", "save", "free", "claim", "limited"]):
        hook = "direct_offer"
    else:
        hook = "UGC_testimonial" if format_type == "video" else "Problem-agitation"

    # Emotional angle
    if any(w in copy_lower for w in ["today", "now", "hurry", "hours left", "last chance"]):
        angle = "urgency"
    elif any(w in copy_lower for w in ["transform", "best", "level up", "dream", "pro"]):
        angle = "aspiration"
    elif any(w in copy_lower for w in ["guarantee", "official", "proven", "certified", "trusted"]):
        angle = "trust_authority"
    else:
        angle = "fear_pain_point"

    # Offer structure
    if "%" in copy_lower or "off" in copy_lower:
        offer = "discount_percent"
    elif "buy 1" in copy_lower or "bogo" in copy_lower:
        offer = "BOGO"
    elif "bundle" in copy_lower or "pack" in copy_lower:
        offer = "bundle"
    elif "free trial" in copy_lower or "try free" in copy_lower:
        offer = "free_trial"
    elif "limited" in copy_lower or "today only" in copy_lower:
        offer = "limited_time"
    else:
        offer = "direct_value"

    # Visual style
    if format_type == "video":
        visual = "UGC_talking_head"
    elif format_type == "carousel":
        visual = "studio_product_shot"
    else:
        visual = "text_overlay" if len(copy_lower) < 100 else "lifestyle"

    # Pacing structure & tone
    pacing = "first_3s_hook" if format_type == "video" else "static_hold"
    tone = "casual" if any(w in copy_lower for w in ["hey", "guys", "omg", "🔥", "✨"]) else "formal"

    # Funnel stage
    if any(w in cta_lower for w in ["shop", "buy", "order", "get offer"]):
        funnel = "BOF"
    elif any(w in cta_lower for w in ["sign up", "book", "contact", "whatsapp"]):
        funnel = "MOF"
    else:
        funnel = "TOF"

    return {
        "hook_type": hook,
        "emotional_angle": angle,
        "offer_structure": offer,
        "visual_style": visual,
        "pacing_structure": pacing,
        "copy_tone": tone,
        "funnel_stage_inference": funnel,
    }


async def tag_ad_structural_fields(
    ad_copy: str,
    cta_text: str = "",
    format_type: str = "image",
    destination_type: str = "Website",
    longevity_tier: str = "validated",
    media_url: Optional[str] = None,
    extracted_frames: Optional[List[str]] = None,
    transcript_text: Optional[str] = None,
) -> Tuple[Dict[str, Any], str]:
    """
    Step 3 & 4 Tagging pass.
    Attempts Azure OpenAI LLM call for fixed-enum JSON output, incorporating multi-frame keyframes and audio transcript if available.
    Returns: Tuple[tags_dict, structural_summary_text]
    """
    tags = None

    if settings.AZURE_OPENAI_VISION_ENDPOINT and settings.AZURE_OPENAI_VISION_KEY:
        try:
            client = AsyncAzureOpenAI(
                api_key=settings.AZURE_OPENAI_VISION_KEY,
                api_version="2024-12-01-preview",
                azure_endpoint=settings.AZURE_OPENAI_VISION_ENDPOINT,
            )

            system_prompt = (
                "You are an expert ad intelligence classifier. Classify the ad copy into fixed Enum categories.\n"
                f"hook_type MUST be one of: {HOOK_TYPES}\n"
                f"emotional_angle MUST be one of: {EMOTIONAL_ANGLES}\n"
                f"offer_structure MUST be one of: {OFFER_STRUCTURES}\n"
                f"visual_style MUST be one of: {VISUAL_STYLES}\n"
                f"pacing_structure MUST be one of: {PACING_STRUCTURES}\n"
                f"copy_tone MUST be one of: {COPY_TONES}\n"
                f"funnel_stage_inference MUST be one of: {FUNNEL_STAGES}\n"
                "Return ONLY valid JSON matching this schema."
            )

            prompt_text = f"Ad Copy:\n{ad_copy}\n\nCTA Button: {cta_text}\nFormat: {format_type}\nDestination: {destination_type}"
            if transcript_text:
                prompt_text += f"\n\nVideo Audio/Speech Transcript:\n{transcript_text}"

            user_content = [
                {"type": "text", "text": prompt_text}
            ]

            # Process up to 5 visual keyframes across timeline
            frames_to_process = (extracted_frames or [])[:5]
            if not frames_to_process and media_url and (media_url.startswith("http://") or media_url.startswith("https://")):
                frames_to_process = [media_url]

            images_attached = 0
            for f_url in frames_to_process:
                b64_data_url = await fetch_image_as_base64(f_url)
                if b64_data_url:
                    user_content.append({
                        "type": "image_url",
                        "image_url": {"url": b64_data_url}
                    })
                    images_attached += 1

            if images_attached > 0:
                print(f"[VISION_AI] Performing visual asset inspection on {images_attached} keyframe image payload(s)...", flush=True)
                logger.info(f"[VISION_AI] Performing visual asset inspection on {images_attached} keyframe image payload(s)...")
            else:
                print(f"[LLM_TEXT] Analyzing ad text & copy structural pattern...", flush=True)
                logger.info(f"[LLM_TEXT] Analyzing ad text & copy structural pattern...")

            messages = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ]

            print(f"🤖 [VISION_AI] Calling Azure OpenAI Model deployment '{settings.AZURE_OPENAI_VISION_DEPLOYMENT}' at endpoint '{settings.AZURE_OPENAI_VISION_ENDPOINT}'...", flush=True)
            logger.info(f"[VISION_AI] Calling Azure OpenAI Model deployment '{settings.AZURE_OPENAI_VISION_DEPLOYMENT}'")

            response = await client.chat.completions.create(
                model=settings.AZURE_OPENAI_VISION_DEPLOYMENT,
                messages=messages,
                response_format={"type": "json_object"},
                temperature=0.1,
            )

            raw_content = response.choices[0].message.content
            print(f"📥 [VISION_AI_RESPONSE] OpenAI gpt-4o returned raw JSON:\n{raw_content}", flush=True)
            parsed = json.loads(raw_content)

            # Validate enums
            tags = {
                "hook_type": parsed.get("hook_type") if parsed.get("hook_type") in HOOK_TYPES else "Problem-agitation",
                "emotional_angle": parsed.get("emotional_angle") if parsed.get("emotional_angle") in EMOTIONAL_ANGLES else "urgency",
                "offer_structure": parsed.get("offer_structure") if parsed.get("offer_structure") in OFFER_STRUCTURES else "direct_value",
                "visual_style": parsed.get("visual_style") if parsed.get("visual_style") in VISUAL_STYLES else "UGC_talking_head",
                "pacing_structure": parsed.get("pacing_structure") if parsed.get("pacing_structure") in PACING_STRUCTURES else "static_hold",
                "copy_tone": parsed.get("copy_tone") if parsed.get("copy_tone") in COPY_TONES else "casual",
                "funnel_stage_inference": parsed.get("funnel_stage_inference") if parsed.get("funnel_stage_inference") in FUNNEL_STAGES else "TOF",
            }
            print(f"[VISION_AI] Visual & Structural Tagging complete: Hook='{tags['hook_type']}', VisualStyle='{tags['visual_style']}', Angle='{tags['emotional_angle']}'", flush=True)
            logger.info(f"[VISION_AI] Visual & Structural Tagging complete: Hook='{tags['hook_type']}', VisualStyle='{tags['visual_style']}', Angle='{tags['emotional_angle']}'")

        except Exception as e:
            logger.warning(f"⚠️ LLM Tagging call failed, falling back to heuristic tagging: {e}")

    if not tags:
        tags = heuristic_fallback_tagging(ad_copy, cta_text, format_type)

    summary_text = build_structural_summary(tags, destination_type, longevity_tier)
    return tags, summary_text
