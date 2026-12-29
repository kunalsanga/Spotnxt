from agents.state import AgentState
import logging

logger = logging.getLogger(__name__)

# ----------------------------------
# TEXT SCORING FUNCTIONS (The "Science")
# ----------------------------------

def _score_message_clarity(c):
    """Checks if text is concise and clear."""
    text = f"{c.get('headline', '')}{c.get('primary_text', '')}".strip()
    if len(text) > 40:
        return 20
    if len(text) > 15:
        return 15
    return 5


def _score_framework_fit(c):
    """Checks if a known framework (AIDA/PAS) was detected."""
    framework = c.get("framework")
    return 20 if framework in {"PAS", "AIDA", "BEFORE_AFTER", "UGC"} else 10


def _score_cta(c):
    """Checks if a Call to Action exists."""
    return 20 if c.get("cta") else 5


def _score_hook(c):
    """Checks for 'trigger words' in the headline."""
    headline = (c.get("headline") or "").lower()
    return 20 if any(
        h in headline for h in ("how", "why", "tired", "struggling", "stop")
    ) else 10


def _score_format(c):
    """Video and Carousel usually outperform static images."""
    return 20 if c.get("creative_type") in {"VIDEO", "CAROUSEL"} else 10


# ----------------------------------
# HYBRID SCORING NODE (FIXED)
# ----------------------------------

async def creative_scoring_node(state: AgentState):
    """
    Scores creatives using a hybrid model:
    - 60% AI visual quality
    - 40% copy / framework heuristics

    IMPORTANT:
    - This node MUST preserve `creatives` in state
    """

    logger.info("💯 [SCORING] Calculating Hybrid Ad Scores...")

    # ⚠️ Always work on a COPY of state
    new_state = dict(state)

    creatives = new_state.get("creatives")

    # ----------------------------------
    # SAFETY CHECKS
    # ----------------------------------
    if not creatives:
        logger.warning(
            "⚠️ [SCORING] No creatives found in state. Skipping scoring."
        )
        # ❗ DO NOT REMOVE creatives key
        new_state["creatives"] = []
        return new_state

    logger.info(f"🎨 [SCORING] Creatives received: {len(creatives)}")

    # ----------------------------------
    # SCORE EACH CREATIVE
    # ----------------------------------
    for c in creatives:
        # 1️⃣ Text / Metadata Score (Max 100)
        txt_clarity = _score_message_clarity(c)
        txt_framework = _score_framework_fit(c)
        txt_cta = _score_cta(c)
        txt_hook = _score_hook(c)
        txt_format = _score_format(c)

        raw_text_score = (
            txt_clarity
            + txt_framework
            + txt_cta
            + txt_hook
            + txt_format
        )

        # 2️⃣ AI Visual Score (Default = 50)
        ai_visual_score = c.get("ai_visual_score", 50)
        try:
            ai_visual_score = int(ai_visual_score)
        except Exception:
            ai_visual_score = 50

        # 3️⃣ Hybrid Weighted Score
        final_score = int(
            round((ai_visual_score * 0.6) + (raw_text_score * 0.4))
        )

        # 4️⃣ Severity Bucket
        if final_score >= 85:
            severity = "Excellent"
        elif final_score >= 70:
            severity = "Good"
        elif final_score >= 50:
            severity = "Average"
        else:
            severity = "Needs Improvement"

        # 5️⃣ Update Creative Object (IN-PLACE)
        c["score"] = final_score
        c["severity"] = severity
        c["score_breakdown"] = {
            "overall_score": final_score,
            "visual_quality": ai_visual_score,
            "copy_strength": raw_text_score,
            "details": {
                "visual_weight": "60%",
                "text_weight": "40%",
                "hook_found": txt_hook > 10,
                "framework_detected": c.get("framework") or "None",
            },
        }

    # ----------------------------------
    # 🚨 CRITICAL FIX
    # ----------------------------------
    # Creatives MUST be passed forward
    new_state["creatives"] = creatives

    logger.info(
        f"✅ [SCORING] Scoring complete. Creatives preserved: {len(creatives)}"
    )

    return new_state
