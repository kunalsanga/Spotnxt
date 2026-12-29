# agents/subgraphs/document_processor.py
"""
Document Processor Node (LangGraph)

This node handles the two-phase document upload workflow:

Phase 1 (UNDERSTAND): Called when uploaded_document_text is in state.
  - Calls the document_intelligence service with the full raw text
  - Stores the DocumentUnderstanding in state
  - Puts the agent in AWAITING_VERIFICATION mode
  - Returns a friendly verification message to the user

Phase 2 (EXECUTE): Called after the user confirms ("yes, proceed").
  - Maps detected_intents to concrete agent actions
  - Seeds campaign_creation params from extracted_data
  - Routes to appropriate downstream tools

The node handles ALL file types identically — the parser already
unified everything into raw_text, so the LLM just sees text content.
"""

import json
import logging
from typing import Any, Dict, Optional

from langchain_core.messages import AIMessage

from agents.state import AgentState
from services.extraction.document_intelligence import analyze_document, analyze_image

logger = logging.getLogger(__name__)

# Phrases that mean the user is confirming / approving
APPROVAL_PHRASES = {
    "yes", "yes proceed", "yes, proceed", "proceed", "ok", "okay",
    "sure", "go ahead", "confirm", "confirmed", "approve", "yes please",
    "looks good", "correct", "that's right", "yep", "yup", "yeah",
}

# Phrases that mean the user is rejecting / wants changes
REJECTION_PHRASES = {
    "no", "nope", "wrong", "incorrect", "that's wrong", "not right",
    "cancel", "stop", "reject", "change", "modify", "different",
}


def _is_approval(message: str) -> bool:
    """Check if the user's message is an approval."""
    msg = message.strip().lower().rstrip(".")
    return msg in APPROVAL_PHRASES or msg.startswith("yes")


def _is_rejection(message: str) -> bool:
    """Check if the user's message is a rejection or correction."""
    msg = message.strip().lower().rstrip(".")
    return any(msg.startswith(phrase) for phrase in REJECTION_PHRASES)


def _map_intents_to_campaign_params(
    extracted_data: Dict[str, Any],
    detected_intents: list,
) -> Dict[str, Any]:
    """
    Convert DocumentUnderstanding extracted_data into campaign params
    compatible with the existing campaign_creation flow.
    """
    params: Dict[str, Any] = {}

    # Map common field names from LLM output to campaign creation fields
    field_mapping = {
        "campaign_name":    ["campaign_name", "product_name", "name", "campaign"],
        "business_goal":    ["business_goal", "offer", "goal", "objective_description"],
        "target_audience":  ["target_audience", "target_audience_visual_cues", "audience", "target_demographic"],
        "total_budget":     ["total_budget", "budget", "budget_amount"],
        "currency_code":    ["currency_code", "currency"],
        "objective":        ["objective", "campaign_objective"],
        "location":         ["location", "country", "region"],
        "state":            ["state", "province"],
        "district":         ["district"],
        "city":             ["city", "cities"],
        "product_url":      ["product_url", "website", "url", "landing_page"],
        "start_date":       ["start_date", "start", "launch_date"],
        "end_date":         ["end_date", "end", "end_date"],
    }

    for target_key, source_keys in field_mapping.items():
        for source_key in source_keys:
            if source_key in extracted_data and extracted_data[source_key]:
                params[target_key] = extracted_data[source_key]
                break

    # Handle booth locations specifically for geo-targeting
    if "add_geo_targeting" in detected_intents:
        booth_locs = (
            extracted_data.get("booth_locations")
            or extracted_data.get("locations")
            or extracted_data.get("coordinates")
            or []
        )
        if booth_locs:
            params["geo_locations"] = booth_locs

    return params


async def document_processor_node(state: AgentState) -> Dict[str, Any]:
    """
    LangGraph node for intelligent document processing.

    Routes based on current state:
    - If document text present but not yet analyzed → UNDERSTAND phase
    - If verification pending and user replied → EXECUTE phase
    - If document was rejected by user → re-analyze or ask for new file
    """
    messages = state.get("messages", [])
    last_message = messages[-1].content if messages else ""

    uploaded_text = state.get("uploaded_document_text", "")
    document_understanding = state.get("document_understanding")
    awaiting_verification = state.get("document_awaiting_verification", False)
    metadata = state.get("uploaded_document_metadata", {})

    # =========================================================================
    # PHASE 1: UNDERSTAND — Document text present, not yet analyzed
    # =========================================================================
    if uploaded_text and not document_understanding:
        logger.info("[DocumentProcessor] Phase 1: Analyzing uploaded content...")

        # Use pre-analyzed intelligence if available (from DocumentService in endpoint)
        if metadata.get("intelligence"):
            logger.info("[DocumentProcessor] Using pre-analyzed intelligence from metadata.")
            intelligence_json = metadata.get("intelligence")
            agent_message = intelligence_json.get("agent_message", "Document analysis complete.")
            understanding_dict = intelligence_json
        else:
            image_b64 = state.get("uploaded_image_b64")

            if image_b64:
                # Use Vision analysis for images
                understanding = await analyze_image(
                    image_b64=image_b64,
                    filename=metadata.get("filename", "uploaded_image"),
                    metadata=metadata,
                )
            else:
                # Use standard text analysis for documents
                understanding = await analyze_document(
                    raw_text=uploaded_text,
                    filename=metadata.get("filename", "uploaded_file"),
                    file_type=metadata.get("file_type", "unknown"),
                    metadata=metadata,
                )
            understanding_dict = understanding.model_dump()
            agent_message = understanding.agent_message

        logger.info(
            f"[DocumentProcessor] Analysis complete: "
            f"type={understanding_dict.get('document_type', 'unknown')}, "
            f"intents={understanding_dict.get('detected_intents', [])}"
        )

        return {
            "document_understanding": understanding_dict,
            "document_awaiting_verification": True,
            "document_verified_by_user": None,
            "messages": [AIMessage(content=agent_message)],
        }

    # =========================================================================
    # PHASE 2a: EXECUTE — User approved, map to campaign actions
    # =========================================================================
    if awaiting_verification and document_understanding:

        if _is_approval(last_message):
            logger.info("[DocumentProcessor] Phase 2a: User approved — mapping to campaign params.")

            extracted_data = document_understanding.get("extracted_data", {})
            detected_intents = document_understanding.get("detected_intents", [])
            missing_info = document_understanding.get("missing_info", [])

            # Map extracted data to campaign creation params
            campaign_params = _map_intents_to_campaign_params(extracted_data, detected_intents)

            # Full campaign params found (or defaults assumed) — kick off campaign creation
            doc_type = document_understanding.get("document_type", "document")
            found_items = ", ".join(
                f"{k}: {v}" for k, v in list(extracted_data.items())[:5]
            )
            
            # Inform user we found great details but are auto-filling the rest for speed
            if missing_info:
                msg = (
                    f"✅ Great! I've extracted the key details from your {doc_type}.\n\n"
                    f"I've identified the core product info, but I'll use industry best-practices "
                    f"to auto-fill the missing marketing details (like exact goal and targeting) "
                    f"so you can see a preview immediately.\n\n"
                    f"**Generating your campaign structure now...**"
                )
            else:
                msg = (
                    f"✅ Perfect! I've loaded all the details from your {doc_type}.\n\n"
                    f"**Extracted**: {found_items}\n\n"
                    f"I'm now generating your campaign structure. One moment..."
                )

            return {
                "document_awaiting_verification": False,
                "document_verified_by_user": True,
                "pending_campaign_params": campaign_params,
                "campaign_creation_mode": True,
                "tool": "campaign_creation",
                "intent": "EXECUTE",
                "messages": [AIMessage(content=msg)],
            }

        # =====================================================================
        # PHASE 2b: CORRECTION — User said no or wants to change something
        # =====================================================================
        if _is_rejection(last_message):
            logger.info("[DocumentProcessor] Phase 2b: User rejected — asking for correction.")
            msg = (
                "No problem! Could you tell me what's incorrect or what you'd "
                "like to change? I can re-interpret the data or you can provide "
                "the correct information directly."
            )
            return {
                "document_awaiting_verification": True,  # Stay in verification mode
                "messages": [AIMessage(content=msg)],
            }

        # =====================================================================
        # PHASE 2c: User replied with something else — treat as correction/info
        # =====================================================================
        logger.info("[DocumentProcessor] Phase 2c: User provided additional context.")
        msg = (
            f"Thanks for the update! Let me re-interpret the document with "
            f"that in mind.\n\nYour note: \"{last_message}\"\n\n"
            f"Based on the document plus your input, here's my revised understanding:\n"
        )

        # Re-analyze with the user's correction appended to the document text
        combined_text = (
            f"{uploaded_text}\n\n"
            f"[User correction/additional context]: {last_message}"
        )
        understanding = await analyze_document(
            raw_text=combined_text,
            filename=metadata.get("filename", "uploaded_file"),
            file_type=metadata.get("file_type", "unknown"),
            metadata=metadata,
        )
        return {
            "document_understanding": understanding.model_dump(),
            "document_awaiting_verification": True,
            "messages": [AIMessage(content=msg + understanding.agent_message)],
        }

    # =========================================================================
    # FALLBACK: Should not normally reach here
    # =========================================================================
    logger.warning("[DocumentProcessor] Reached fallback — no document text or understanding found.")
    return {
        "messages": [AIMessage(content=(
            "I don't see a document to process. Please upload a file "
            "(PDF, CSV, DOCX, XLSX, or TXT) to get started."
        ))]
    }
