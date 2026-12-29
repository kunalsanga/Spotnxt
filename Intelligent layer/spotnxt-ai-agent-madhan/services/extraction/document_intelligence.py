# services/extraction/document_intelligence.py
"""
Document Intelligence Service

Uses the LLM (powerful model) to intelligently understand the content of
any uploaded document — regardless of format or topic.

The LLM reads the FULL document text and determines:
1. What type of document it is
2. What marketing-relevant data is present
3. What actions the agent should propose
4. What information is missing
5. A clear verification message to display to the user

This is NOT RAG. The entire document is passed in a single LLM call,
giving the model full context to reason holistically about the content.
"""

import logging
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field
from services.llm_api import call_llm_for_json

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Token Safety: Cap raw_text if very large
# ---------------------------------------------------------------------------
# GPT-4 context: ~128k tokens ≈ ~96k words ≈ ~500k characters
# We cap at 80k characters (safe with system prompt overhead)
MAX_TEXT_CHARS = 80_000


# ---------------------------------------------------------------------------
# Output Schema
# ---------------------------------------------------------------------------

class DocumentUnderstanding(BaseModel):
    """
    Structured output from the LLM after analyzing an uploaded document.
    """
    # What is this document?
    document_type: str = Field(
        description=(
            "Classification of the document. Examples: "
            "'campaign_brief', 'booth_location_list', 'event_schedule', "
            "'contact_list', 'product_catalog', 'budget_plan', "
            "'audience_data', 'mixed', 'irrelevant', 'unknown'"
        )
    )
    summary: str = Field(
        description="2-3 sentence human-readable summary of what this document contains."
    )

    # What marketing actions should be taken?
    detected_intents: List[str] = Field(
        description=(
            "List of marketing actions this document implies. Choose from: "
            "create_campaign, add_geo_targeting, set_audience, set_budget, "
            "set_schedule, set_creative_direction, ask_clarification, no_action"
        )
    )

    # The actual data extracted
    extracted_data: Dict[str, Any] = Field(
        description=(
            "All marketing-relevant data points found in the document. "
            "Keys should be descriptive (e.g. campaign_name, total_budget, "
            "booth_locations, target_audience, start_date, objective, etc.)"
        )
    )

    # What's missing?
    missing_info: List[str] = Field(
        description=(
            "Fields needed to proceed but NOT found in the document. "
            "Examples: 'campaign budget', 'campaign objective', 'target audience'"
        )
    )

    # How confident is the LLM?
    confidence: float = Field(
        ge=0.0, le=1.0,
        description="Confidence score 0.0-1.0 in the interpretation."
    )

    # Can we proceed as-is?
    can_proceed: bool = Field(
        description=(
            "True if there's enough data to propose concrete actions. "
            "False if too much critical info is missing."
        )
    )

    # The message to show the user for verification
    agent_message: str = Field(
        description=(
            "A clear, friendly verification message. "
            "Show what was found, what actions are proposed, what's missing. "
            "End with: 'Reply yes, proceed to confirm, or tell me what to change.'"
        )
    )


# ---------------------------------------------------------------------------
# System Prompt
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """You are an expert AI analyst for a Meta Ads marketing platform.
Your job is to read any document a user uploads and:
1. Understand what type of document it is
2. Extract all data relevant to running Meta ad campaigns
3. Propose concrete marketing actions based on what you found
4. Identify missing information that would be needed
5. Write a clear verification message for the user

You must ALWAYS respond with valid JSON matching the requested schema.
Be thorough but concise. Do not hallucinate data that isn't in the document."""


# ---------------------------------------------------------------------------
# Main Function
# ---------------------------------------------------------------------------

async def analyze_document(
    raw_text: str,
    filename: str,
    file_type: str,
    metadata: Optional[Dict[str, Any]] = None,
) -> DocumentUnderstanding:
    """
    Analyze an uploaded document using the LLM.

    Reads the full document text and returns a structured understanding
    of what the document contains and what actions should be taken.

    Args:
        raw_text:  Unified text representation of the document (from document_parser).
        filename:  Original filename for context.
        file_type: Detected type: "pdf", "csv", "xlsx", "docx", "txt", "json".
        metadata:  Optional metadata (page count, row count, sheet names, etc.)

    Returns:
        DocumentUnderstanding with extracted data and proposed actions.
    """
    if not raw_text or not raw_text.strip():
        logger.warning("[DocumentIntelligence] Empty document text received.")
        return DocumentUnderstanding(
            document_type="unknown",
            summary="The uploaded document appears to be empty or unreadable.",
            detected_intents=["ask_clarification"],
            extracted_data={},
            missing_info=["document content"],
            confidence=0.0,
            can_proceed=False,
            agent_message=(
                "📄 I tried to read your file but it appears to be empty or "
                "unreadable. Could you try uploading a different file, or "
                "paste the content directly into the chat?"
            ),
        )

    # Safety cap for very large documents
    truncated = False
    text_to_analyze = raw_text
    if len(raw_text) > MAX_TEXT_CHARS:
        text_to_analyze = raw_text[:MAX_TEXT_CHARS]
        truncated = True
        logger.info(
            f"[DocumentIntelligence] Document truncated from {len(raw_text)} "
            f"to {MAX_TEXT_CHARS} chars for LLM safety."
        )

    meta_str = ""
    if metadata:
        meta_str = f"\nFile metadata: {metadata}"

    truncation_note = (
        "\n[Note: This document was very large. Only the first portion was analyzed.]"
        if truncated else ""
    )

    prompt = f"""You are analyzing an uploaded file for a Meta Ads marketing platform.

File details:
- Filename: {filename}
- File type: {file_type}
{meta_str}
{truncation_note}

Here is the FULL content of the document:
---
{text_to_analyze}
---

Analyze this document carefully and respond with a JSON object with these fields:
{{
  "document_type": "<classification>",
  "summary": "<2-3 sentence summary>",
  "detected_intents": ["<action1>", "<action2>"],
  "extracted_data": {{
    "<key>": "<value>",
    ...
  }},
  "missing_info": ["<missing field 1>", ...],
  "confidence": <0.0-1.0>,
  "can_proceed": <true|false>,
  "agent_message": "<full verification message for the user>"
}}

Document type options: campaign_brief, booth_location_list, event_schedule, 
contact_list, product_catalog, budget_plan, audience_data, mixed, irrelevant, unknown

Intent options: create_campaign, add_geo_targeting, set_audience, set_budget, 
set_schedule, set_creative_direction, ask_clarification, no_action

For agent_message:
- Use emojis to make it friendly
- List exactly what was found in the document
- List what actions you're proposing
- List what information is still needed
- End with: "Reply 'yes, proceed' to confirm, or tell me what to change."
- If document is irrelevant/unknown, say so clearly and ask what they'd like to do.

Important notes for extracted_data:
- For booth locations: include lat, lng, name, address if present
- For budgets: include the amount AND currency if specified
- For dates: include in a readable format
- For target audience: include age, gender, interests, location if specified
- CRITICAL: Search for "Hard Proof & Stats" (e.g., "92% Placement", "32 LPA package", "400+ recruiters", "NIRF Rank 10"). Extract these into a key called "key_stats" so they can be featured in ad visuals.
"""

    logger.info(f"[DocumentIntelligence] Analyzing document: {filename} ({file_type})")

    result_dict = await call_llm_for_json(prompt, model_type="powerful")

    if not result_dict:
        logger.error("[DocumentIntelligence] LLM returned no response.")
        return DocumentUnderstanding(
            document_type="unknown",
            summary="The AI could not analyze this document at this time.",
            detected_intents=["ask_clarification"],
            extracted_data={},
            missing_info=["all fields — analysis failed"],
            confidence=0.0,
            can_proceed=False,
            agent_message=(
                "⚠️ I encountered an issue analyzing your document. "
                "Please try again, or paste the key details directly as a message."
            ),
        )

    try:
        understanding = DocumentUnderstanding(**result_dict)
        logger.info(
            f"[DocumentIntelligence] ✅ Analysis complete: "
            f"type={understanding.document_type}, "
            f"intents={understanding.detected_intents}, "
            f"confidence={understanding.confidence:.2f}"
        )
        return understanding
    except Exception as e:
        logger.error(f"[DocumentIntelligence] Schema validation failed: {e}", exc_info=True)
        # Attempt a graceful partial result
        return DocumentUnderstanding(
            document_type=result_dict.get("document_type", "unknown"),
            summary=result_dict.get("summary", "Document analyzed with partial results."),
            detected_intents=result_dict.get("detected_intents", ["ask_clarification"]),
            extracted_data=result_dict.get("extracted_data", {}),
            missing_info=result_dict.get("missing_info", []),
            confidence=float(result_dict.get("confidence", 0.5)),
            can_proceed=bool(result_dict.get("can_proceed", False)),
            agent_message=result_dict.get(
                "agent_message",
                "📄 I analyzed your document but had trouble formatting the results. "
                "Here's what I found: " + str(result_dict.get("extracted_data", {}))
            ),
        )
async def analyze_image(
    image_b64: str,
    filename: str,
    metadata: Optional[Dict[str, Any]] = None,
) -> DocumentUnderstanding:
    """
    Analyze an uploaded image using a Multimodal LLM (Vision).
    """
    prompt = f"""You are an expert AI visual analyst for a Meta Ads marketing platform.
You are looking at an uploaded image (flyer, ad, poster, or product photo).

File details:
- Filename: {filename}
{f"- Metadata: {metadata}" if metadata else ""}

Analyze this image carefully and extract all marketing-relevant details into a JSON object.
Focus on:
1. Product/Service Name: What is being advertised?
2. Main Offer: Is there a discount, a free trial, or a specific deal?
3. Core Value Prop: Why should someone care?
4. Target Audience: Based on the visual style, colors, and text, who is this for?
5. Visual Style: Describe the vibe (e.g., "Professional/CLean", "Vibrant/Energetic", "Luxury/Minimalist").
6. Call to Action: What does the image tell the user to do?
7. Details: Extract phone numbers, URLs, addresses, or specific names (like coaches or speakers).

Response format:
{{
  "document_type": "ad_creative_image",
  "summary": "<2-3 sentence summary of the visual content>",
  "detected_intents": ["create_campaign", "set_creative_direction", "ask_clarification"],
  "extracted_data": {{
    "product_name": "...",
    "offer": "...",
    "value_prop": "...",
    "target_audience_visual_cues": "...",
    "brand_vibe": "...",
    "cta": "...",
    "contact_info": "...",
    "campaign_name": "<Suggest a name based on the creative>"
  }},
  "missing_info": ["<What details are needed that aren't in the image?>"],
  "confidence": <0.0-1.0>,
  "can_proceed": <true|false>,
  "agent_message": "<friendly message explaining what you saw and proposing a campaign>"
}}

Important: End the agent_message with: "Reply 'yes, proceed' to confirm these details, or tell me what to change."
"""

    logger.info(f"[DocumentIntelligence] Analyzing image: {filename}")

    # Call LLM with image support
    from services.llm_api import call_llm
    response_str = await call_llm(prompt, model_type="powerful", is_json=True, image_b64=image_b64)
    
    if not response_str:
        return DocumentUnderstanding(
            document_type="unknown",
            summary="The AI could not analyze this image.",
            detected_intents=["ask_clarification"],
            extracted_data={},
            missing_info=["image analysis failed"],
            confidence=0.0,
            can_proceed=False,
            agent_message="⚠️ I had trouble seeing the image clearly. Could you try uploading it again or describe it?"
        )

    try:
        import json
        result_dict = json.loads(response_str)
        return DocumentUnderstanding(**result_dict)
    except Exception as e:
        logger.error(f"[DocumentIntelligence] Image analysis failed to parse: {e}")
        return DocumentUnderstanding(
            document_type="unknown",
            summary="Image analysis failed.",
            detected_intents=["ask_clarification"],
            extracted_data={},
            missing_info=["parsing error"],
            confidence=0.0,
            can_proceed=False,
            agent_message="⚠️ I saw the image but couldn't structure the data properly."
        )
