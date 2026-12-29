# services/meta/creative_replacement_service.py
"""
Creative Replacement Service — Autonomous Ad Regeneration

When the deep audit engine flags an ad for `creative_swap`, this service:
  1. Analyses the failing ad's issues (low CTR, no conversions, weak hook)
  2. Uses the LLM to generate improved ad copy that addresses the specific root cause
  3. Generates a new image via Gemini/DALL-E
  4. Uploads the image to the Meta Ad Account
  5. Creates a new Ad Creative + Ad in the SAME ad set
  6. Pauses the old underperforming ad

The result: the campaign never stalls — a better ad automatically replaces
the failing one.
"""

import json
import logging
import re
import base64
from typing import Any, Dict, List, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from services.meta.meta_api import MetaAdsService
from services.llm_api import call_llm
from services.meta.image_generator import generate_gemini_image_b64, generate_dalle_image_b64

log = logging.getLogger("creative_replacement_service")


# ---------------------------------------------------------------------------
# 1. LLM Prompt — Generate replacement ad copy
# ---------------------------------------------------------------------------

_REPLACEMENT_COPY_PROMPT = """\
You are a world-class Meta Ads copywriter. An existing ad is underperforming and needs to be replaced.

FAILING AD CONTEXT:
- Ad Name: {ad_name}
- Current Metrics: CTR={ctr}%, CPC=₹{cpc}, Impressions={impressions}, Clicks={clicks}
- Campaign Objective: {objective}
- Issue: {issue_title}
- Root Cause: {root_cause}
- Evidence: {evidence}
- Audience: {audience_hint}

WHAT WENT WRONG:
{diagnosis_summary}

YOUR TASK:
Generate a REPLACEMENT ad that directly fixes the identified issues.
- If the hook was weak → create a scroll-stopping, curiosity-driven opener
- If CTR was low → use a bold question, surprising stat, or emotional trigger
- If no conversions → align the copy with the landing page promise
- If creative was generic → make it specific, benefit-driven, urgent

Return ONLY valid JSON (no markdown, no explanation):
{{
  "ad_name": "<descriptive name for the new ad>",
  "primary_text": "<125 chars max — emotionally compelling, benefit-driven, specific to the audience. Start with the hook.>",
  "headline": "<40 chars max — bold, benefit-driven headline>",
  "description": "<30 chars max — supporting proof or urgency>",
  "call_to_action": "<LEARN_MORE | SHOP_NOW | SIGN_UP | GET_QUOTE | CONTACT_US | SEND_MESSAGE | ORDER_NOW | GET_OFFER | BOOK_NOW>",
  "image_prompt": "<detailed prompt to generate a scroll-stopping ad image. Include: visual style, subject, mood, colors, composition. Must be specific to this product/audience.>",
  "fix_explanation": "<1 sentence explaining what you changed and why it will perform better>"
}}
"""


# ---------------------------------------------------------------------------
# 2. Generate replacement copy via LLM
# ---------------------------------------------------------------------------

async def generate_replacement_copy(
    fix: Dict[str, Any],
    ad_details: Dict[str, Any],
    objective: str = "OUTCOME_AWARENESS",
    audience_hint: str = "general audience",
) -> Optional[Dict[str, Any]]:
    """
    Use the LLM to generate improved ad copy based on the audit diagnosis.

    Args:
        fix: The auto_fix entry from deep_diagnosis
        ad_details: Current ad metrics and info
        objective: Campaign objective
        audience_hint: Description of the target audience

    Returns:
        Dict with ad_name, primary_text, headline, description, call_to_action,
        image_prompt, fix_explanation. Or None on failure.
    """
    metrics = ad_details.get("metrics", {})

    # Build a diagnosis summary from issues
    issues = ad_details.get("issues", [])
    diagnosis_lines = []
    for issue in issues:
        diagnosis_lines.append(
            f"- {issue['title']}: {issue.get('root_cause', 'Unknown cause')}"
        )
    diagnosis_summary = "\n".join(diagnosis_lines) if diagnosis_lines else "Ad is underperforming vs benchmarks."

    prompt = _REPLACEMENT_COPY_PROMPT.format(
        ad_name=fix.get("entity_name", "Unknown Ad"),
        ctr=metrics.get("ctr", 0),
        cpc=metrics.get("cpc", 0),
        impressions=metrics.get("impressions", 0),
        clicks=metrics.get("clicks", 0),
        objective=objective,
        issue_title=fix.get("issue_title", "Underperforming ad"),
        root_cause=fix.get("root_cause", "Unknown"),
        evidence=fix.get("evidence", "N/A"),
        audience_hint=audience_hint,
        diagnosis_summary=diagnosis_summary,
    )

    try:
        raw_response = await call_llm(prompt, model_type="fast", is_json=True)
        if not raw_response:
            log.error("[CREATIVE-REPLACE] LLM returned empty response")
            return None

        # Parse JSON
        cleaned = re.sub(r"```(?:json)?", "", raw_response).strip().strip("`").strip()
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

        result = json.loads(cleaned)
        log.info(f"[CREATIVE-REPLACE] Generated replacement: {result.get('ad_name', 'N/A')}")
        return result

    except json.JSONDecodeError as e:
        log.error(f"[CREATIVE-REPLACE] Failed to parse LLM JSON: {e}")
        return None
    except Exception as e:
        log.error(f"[CREATIVE-REPLACE] LLM call failed: {e}", exc_info=True)
        return None


# ---------------------------------------------------------------------------
# 3. Generate + upload image
# ---------------------------------------------------------------------------

async def generate_and_upload_image(
    image_prompt: str,
    ad_account_id: str,
    access_token: str,
) -> Optional[Dict[str, str]]:
    """
    Generate an image using Gemini (primary) or DALL-E (fallback),
    then upload it to the Meta ad account.

    Returns: {"image_hash": "...", "image_url": "..."} or None
    """
    meta = MetaAdsService()

    # Try Gemini first, fall back to DALL-E
    image_b64 = await generate_gemini_image_b64(image_prompt)
    source = "Gemini"

    if not image_b64:
        log.info("[CREATIVE-REPLACE] Gemini failed, trying DALL-E...")
        image_b64 = await generate_dalle_image_b64(image_prompt)
        source = "DALL-E"

    if not image_b64:
        log.error("[CREATIVE-REPLACE] Both image generators failed")
        return None

    # Decode base64 to bytes
    image_bytes = base64.b64decode(image_b64)
    log.info(f"[CREATIVE-REPLACE] ✅ Image generated via {source} ({len(image_bytes)} bytes)")

    # Upload to Meta
    try:
        upload_result = await meta.upload_image(
            ad_account_id=ad_account_id,
            access_token=access_token,
            image_bytes=image_bytes,
            filename="ai_replacement_ad.jpg",
        )
        image_hash = upload_result.get("image_hash")
        if not image_hash:
            log.error(f"[CREATIVE-REPLACE] Meta upload returned no image_hash: {upload_result}")
            return None

        log.info(f"[CREATIVE-REPLACE] ✅ Image uploaded to Meta: hash={image_hash}")
        return {
            "image_hash": image_hash,
            "image_url": upload_result.get("image_url", ""),
        }
    except Exception as e:
        log.error(f"[CREATIVE-REPLACE] Meta image upload failed: {e}", exc_info=True)
        return None


# ---------------------------------------------------------------------------
# 4. Create replacement ad on Meta
# ---------------------------------------------------------------------------

async def create_replacement_ad(
    ad_account_id: str,
    access_token: str,
    adset_id: str,
    page_id: str,
    copy_data: Dict[str, Any],
    image_hash: str,
    destination_url: str,
    objective: str = "OUTCOME_AWARENESS",
    video_id: str = "",
) -> Optional[Dict[str, Any]]:
    """
    Create a new Ad Creative + Ad in the same ad set as the failing ad.

    Returns: {"ad_id": "...", "creative_id": "...", "ad_name": "..."} or None
    """
    meta = MetaAdsService()
    ad_name = copy_data.get("ad_name", "AI Replacement Ad")

    # Step 1: Create Ad Creative
    try:
        creative_params = {
            "ad_copy": {
                "primary_text": copy_data.get("primary_text", ""),
                "headline": copy_data.get("headline", ""),
                "description": copy_data.get("description", ""),
            },
            "creative": {
                "image_hash": image_hash,
                "video_id": video_id,
                "call_to_action": copy_data.get("call_to_action", "LEARN_MORE"),
                "destination_url": destination_url,
            },
            "page_id": page_id,
            "objective": objective,
            "creative_name": f"[AI-FIX] {ad_name}",
        }

        creative_result = await meta.create_ad_creative(
            ad_account_id=ad_account_id,
            access_token=access_token,
            creative_params=creative_params,
        )
        creative_id = creative_result.get("id")
        if not creative_id:
            log.error(f"[CREATIVE-REPLACE] Creative creation returned no ID: {creative_result}")
            return None

        log.info(f"[CREATIVE-REPLACE] ✅ Creative created: {creative_id}")

    except Exception as e:
        log.error(f"[CREATIVE-REPLACE] Creative creation failed: {e}", exc_info=True)
        return None

    # Step 2: Create Ad (link to ad set + creative)
    try:
        ad_params = {
            "ad_name": f"[AI-FIX] {ad_name}",
            "fb_adset_id": adset_id,
            "fb_creative_id": creative_id,
        }

        ad_result = await meta.create_ad(
            ad_account_id=ad_account_id,
            access_token=access_token,
            ad_params=ad_params,
        )
        ad_id = ad_result.get("id")
        if not ad_id:
            log.error(f"[CREATIVE-REPLACE] Ad creation returned no ID: {ad_result}")
            return None

        log.info(f"[CREATIVE-REPLACE] ✅ Replacement Ad created: {ad_id}")

        return {
            "ad_id": ad_id,
            "creative_id": creative_id,
            "ad_name": f"[AI-FIX] {ad_name}",
        }

    except Exception as e:
        log.error(f"[CREATIVE-REPLACE] Ad creation failed: {e}", exc_info=True)
        return None


# ---------------------------------------------------------------------------
# 5. Full replacement pipeline
# ---------------------------------------------------------------------------

async def replace_underperforming_ad(
    fix: Dict[str, Any],
    ad_diagnosis: Dict[str, Any],
    ad_account_id: str,
    access_token: str,
    page_id: str,
    objective: str = "OUTCOME_AWARENESS",
    audience_hint: str = "general audience",
    destination_url: str = "",
) -> Dict[str, Any]:
    """
    Full autonomous replacement pipeline:
      1. Generate new ad copy via LLM
      2. Generate + upload new image
      3. Create new Ad Creative + Ad in the same ad set
      4. Pause the old failing ad

    Returns a result dict with status and details.
    """
    entity_id = fix.get("entity_id", "")
    adset_id = ad_diagnosis.get("adset_id", "")

    log.info(f"[CREATIVE-REPLACE] Starting replacement for ad {entity_id} in adset {adset_id}")

    # Step 1: Generate replacement copy
    copy_data = await generate_replacement_copy(
        fix=fix,
        ad_details=ad_diagnosis,
        objective=objective,
        audience_hint=audience_hint,
    )

    if not copy_data:
        return {
            "status": "error",
            "entity_id": entity_id,
            "stage": "copy_generation",
            "error": "Failed to generate replacement ad copy via LLM",
        }

    # Get destination URL and video ID from the old ad first to know if it's a video ad
    video_id = ""
    old_image_hash = ""
    try:
        meta = MetaAdsService()
        old_ad = await meta.get_entity_details(
            entity_id, access_token,
            fields="id,creative{id,video_id,image_hash,effective_object_story_id,object_story_spec}"
        )
        creative_data = old_ad.get("creative", {}) or {}
        video_id = creative_data.get("video_id") or ""
        old_image_hash = creative_data.get("image_hash") or ""
        
        oss = creative_data.get("object_story_spec", {}) or {}
        
        # Check video_id inside video_data if not directly under creative
        if not video_id:
            video_id = oss.get("video_data", {}).get("video_id") or ""
        if not old_image_hash:
            old_image_hash = oss.get("video_data", {}).get("image_hash") or ""

        if not destination_url:
            # 1. Check link_data
            link_data = oss.get("link_data") or {}
            destination_url = link_data.get("link") or ""
            if not destination_url:
                destination_url = link_data.get("call_to_action", {}).get("value", {}).get("link") or ""
                
            # 2. Check video_data if still empty
            if not destination_url:
                video_data = oss.get("video_data") or {}
                destination_url = video_data.get("call_to_action", {}).get("value", {}).get("link") or ""
    except Exception as e:
        log.warning(f"[CREATIVE-REPLACE] Could not fetch old ad details: {e}")

    # Fallback to Facebook page if still empty to prevent Meta 400 Bad Request (missing link)
    if not destination_url and page_id:
        destination_url = f"https://www.facebook.com/{page_id}"
        log.info(f"[CREATIVE-REPLACE] Destination URL was empty. Falling back to page URL: {destination_url}")

    # Step 2: Generate + upload image (only if it is NOT a video ad, OR if the video ad lacks a thumbnail)
    image_data = None
    image_hash = old_image_hash
    if not video_id or not image_hash:
        image_prompt = copy_data.get("image_prompt", "")
        if image_prompt:
            image_data = await generate_and_upload_image(
                image_prompt=image_prompt,
                ad_account_id=ad_account_id,
                access_token=access_token,
            )

        if image_data:
            image_hash = image_data.get("image_hash", "")

        if not image_hash:
            log.warning("[CREATIVE-REPLACE] Thumbnail/Image generation failed")
            # Return as partial success only if it's not a video ad (video ads MUST have a thumbnail)
            if not video_id:
                return {
                    "status": "partial",
                    "entity_id": entity_id,
                    "stage": "image_generation",
                    "generated_copy": copy_data,
                    "error": "Image generation failed. Copy was generated but ad was not published.",
                    "fix_explanation": copy_data.get("fix_explanation", ""),
                }

    # Step 3: Create replacement ad on Meta
    new_ad = await create_replacement_ad(
        ad_account_id=ad_account_id,
        access_token=access_token,
        adset_id=adset_id,
        page_id=page_id,
        copy_data=copy_data,
        image_hash=image_hash,
        destination_url=destination_url,
        objective=objective,
        video_id=video_id,
    )

    if not new_ad:
        return {
            "status": "error",
            "entity_id": entity_id,
            "stage": "ad_creation",
            "generated_copy": copy_data,
            "image_hash": image_hash,
            "error": "Failed to create replacement ad on Meta",
        }

    # Step 4: Pause the old ad
    try:
        meta = MetaAdsService()
        await meta.update_ad(entity_id, access_token, {"status": "PAUSED"})
        log.info(f"[CREATIVE-REPLACE] ✅ Old ad {entity_id} paused")
    except Exception as e:
        log.warning(f"[CREATIVE-REPLACE] Failed to pause old ad {entity_id}: {e}")
        # Non-fatal — the new ad is already created

    return {
        "status": "success",
        "entity_id": entity_id,
        "old_ad_paused": True,
        "new_ad": new_ad,
        "generated_copy": {
            "primary_text": copy_data.get("primary_text"),
            "headline": copy_data.get("headline"),
            "description": copy_data.get("description"),
            "call_to_action": copy_data.get("call_to_action"),
        },
        "image": image_data,
        "fix_explanation": copy_data.get("fix_explanation", ""),
    }


# ---------------------------------------------------------------------------
# 6. Batch replacement — process multiple fixes
# ---------------------------------------------------------------------------

async def batch_replace_underperforming_ads(
    fixes: List[Dict[str, Any]],
    ad_diagnoses: List[Dict[str, Any]],
    ad_account_id: str,
    access_token: str,
    page_id: str,
    objective: str = "OUTCOME_AWARENESS",
    audience_hint: str = "general audience",
) -> Dict[str, Any]:
    """
    Process multiple creative_swap fixes in sequence.
    For each fix, runs the full replacement pipeline.

    Returns:
    {
        "status": "success" | "partial" | "error",
        "total_processed": int,
        "successful_replacements": int,
        "failed_replacements": int,
        "results": [...]
    }
    """
    results = []
    success_count = 0
    error_count = 0

    # Build a lookup for ad diagnoses by entity_id
    diag_by_id = {d["entity_id"]: d for d in ad_diagnoses}

    # Only process creative_swap fixes
    creative_fixes = [f for f in fixes if f.get("fix_type") == "creative_swap"]

    # Deduplicate by entity_id (multiple issues on same ad)
    seen_entities = set()
    unique_fixes = []
    for f in creative_fixes:
        if f["entity_id"] not in seen_entities:
            seen_entities.add(f["entity_id"])
            unique_fixes.append(f)

    log.info(f"[CREATIVE-REPLACE] Processing {len(unique_fixes)} creative replacements")

    for fix in unique_fixes:
        entity_id = fix.get("entity_id", "")
        ad_diag = diag_by_id.get(entity_id, {})

        result = await replace_underperforming_ad(
            fix=fix,
            ad_diagnosis=ad_diag,
            ad_account_id=ad_account_id,
            access_token=access_token,
            page_id=page_id,
            objective=objective,
            audience_hint=audience_hint,
        )

        results.append(result)
        if result.get("status") == "success":
            success_count += 1
        else:
            error_count += 1

    overall = "success" if error_count == 0 else ("partial" if success_count > 0 else "error")

    return {
        "status": overall,
        "total_processed": len(unique_fixes),
        "successful_replacements": success_count,
        "failed_replacements": error_count,
        "results": results,
    }
