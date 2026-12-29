"""services/video_ads/agents/script_writer.py

Script Writer Agent — takes a creative brief and generates a structured
ad script using rapid-cut timing for TV-quality output.

15-second ad → 6 rapid-cut segments (~2.5s each)
30-second ad → 5 segments (standard marketing structure)

Supports native language voiceover: if the brief mentions a target
language (Tamil, Hindi, Telugu, etc.) the VO lines are written in
that language while visual directions stay in English.
"""

import logging
from services.llm import LLMService

logger = logging.getLogger(__name__)

# ── Language detection helpers ──────────────────────────────────────────────

_LANGUAGE_KEYWORDS = {
    "tamil":    "ta-IN",
    "hindi":    "hi-IN",
    "telugu":   "te-IN",
    "kannada":  "kn-IN",
    "malayalam":"ml-IN",
    "bengali":  "bn-IN",
    "marathi":  "mr-IN",
    "gujarati": "gu-IN",
}


def detect_language(text: str) -> str:
    """Scan the creative brief for language mentions.
    Returns an IETF language tag (e.g. 'ta-IN') or 'en-US' as default."""
    lower = text.lower()
    for keyword, tag in _LANGUAGE_KEYWORDS.items():
        if keyword in lower:
            return tag
    return "en-US"


_SYSTEM_PROMPT = """You are a world-class advertising film director and copywriter who has written scripts for Apple, Nike, and OpenAI commercials.

You write short-form video ad scripts that feel like REAL TV COMMERCIALS — not marketing copy.

FORMAT — For each segment, write EXACTLY this structure:
  [SEGMENT_TAG timing]
  VO: "The spoken voiceover line."
  Visual: What the camera sees.
  On-screen: Bold text overlay.

CRITICAL RULE — SEPARATING VO FROM VISUAL:
The VO line is ONLY what a voice actor speaks into a microphone to the CUSTOMER.
The Visual line is ONLY what the camera shows on screen.
These are TWO COMPLETELY DIFFERENT THINGS. Never mix them.

BAD VO (describes what's on screen — this is NOT a voiceover):
  VO: "A stressed marketer switches between multiple tools while neon blue light fills the screen."
  VO: "Ultra-cinematic close-up of a busy Chennai coworking space with holographic dashboard."

GOOD VO (speaks directly to the customer — this IS a voiceover):
  VO: "எத்தனை tools-ல போய் ads create பண்றது?"
  VO: "One click. Your campaign's live."
  VO: "SpotNXT — நிமிடங்களில் ad ready."

SCRIPT CRAFT RULES:
1. VO lines must sound like a HUMAN SPEAKING TO ANOTHER HUMAN.
   - Talk to the customer directly. Use "you", "your", "உங்கள்".
   - Sell the product's BENEFIT, not describe the video.
   - Use contractions, rhythm, pauses.
2. Each VO line should be 5-15 words. Spoken in under 2.5 seconds.
3. Write an EMOTIONAL ARC: Tension → Relief → Excitement → Confidence.
   - HOOK: Create anxiety or curiosity (make them STOP scrolling)
   - PROBLEM: Make the pain VISCERAL and relatable
   - REVEAL: The "aha" moment — relief, wonder
   - DEMO: Speed, power, magic
   - PROOF: Hard evidence (numbers, results)
   - CTA: Urgency + simplicity
4. Visual lines describe CINEMATIC shots — specify camera movement:
   "Extreme close-up of fingers frantically switching browser tabs"
   NOT "A person using a computer"
5. On-screen text should be BOLD and MINIMAL — think billboard, not paragraph.

NON-ENGLISH LANGUAGE RULES:
- When writing in a regional language (Tamil, Hindi, etc.), write CULTURALLY AUTHENTIC copy.
  Do NOT translate English marketing jargon. Write the way a native speaker naturally talks.
- Use colloquial, everyday expressions that resonate with the local audience.
- VO lines are written in the native script (e.g., Tamil script for Tamil).
- Visual and On-screen directions stay in English."""


class ScriptWriterAgent:
    """Converts a creative brief into a rapid-cut marketing script."""

    @staticmethod
    async def write_script(creative_brief: str, language: str = "en-US") -> str:
        """Generate a structured ad script from the creative brief.

        Args:
            creative_brief: Output from ``CreativeDirectorAgent``.
            language:       IETF language tag (e.g. 'ta-IN', 'en-US').
        Returns:
            A multi-segment script string.
        """
        is_15s = (
            "15-second" in creative_brief.lower()
            or "15s" in creative_brief.lower()
            or "15 sec" in creative_brief.lower()
        )

        if is_15s:
            # 6 rapid-cut segments for TV-quality pacing (~2.5s each)
            structure = (
                "[HOOK 0-2.5s]        — Tension. Create anxiety or curiosity. Make them stop.\n"
                "[PROBLEM 2.5-5s]     — Pain. Show the struggle in a visceral, relatable way.\n"
                "[REVEAL 5-7.5s]      — Relief. Reveal the product with a dramatic 'aha' moment.\n"
                "[DEMO 7.5-10s]       — Power. Quick showcase of the product doing something magical.\n"
                "[PROOF 10-12.5s]     — Evidence. One hard number, stat, or result.\n"
                "[CTA 12.5-15s]       — Action. One clear, urgent, easy next step."
            )
        else:
            structure = (
                "[HOOK 0-3s]    — Create immediate tension or curiosity.\n"
                "[PROBLEM 3-10s] — Make the viewer's pain point visceral and relatable.\n"
                "[SOLUTION 10-20s] — Reveal the product with cinematic wonder.\n"
                "[VALUE 20-26s]  — Prove it works with hard evidence.\n"
                "[CTA 26-30s]    — One clear, urgent action."
            )

        # Language instruction
        lang_instruction = ""
        if language != "en-US":
            lang_name = next(
                (k.title() for k, v in _LANGUAGE_KEYWORDS.items() if v == language),
                language,
            )
            lang_instruction = (
                f"\n\nCRITICAL LANGUAGE REQUIREMENT:"
                f"\n- Write ALL VO (voiceover) lines in {lang_name} script."
                f"\n- Do NOT translate English marketing jargon. Write the way a native {lang_name} speaker naturally talks in everyday life."
                f"\n- Use colloquial, culturally authentic {lang_name} expressions."
                f"\n- Segment labels [HOOK], Visual Cue, and On-screen text stay in English."
            )

        user_prompt = (
            f"Creative Brief:\n{creative_brief}\n\n"
            f"Write a cinematic TV commercial script following THIS EXACT STRUCTURE:\n{structure}"
            f"{lang_instruction}"
        )

        try:
            llm = LLMService()
            messages = [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user",   "content": user_prompt},
            ]
            response = await llm.client.chat.completions.create(
                model=llm.deployment,
                messages=messages,
                temperature=1,
            )
            return response.choices[0].message.content.strip()
        except Exception as exc:
            logger.error("ScriptWriterAgent LLM call failed: %s", exc)
            if is_15s:
                return (
                    "[HOOK 0-2.5s]\nCapture attention with a bold statement.\n"
                    "[PROBLEM 2.5-5s]\nHighlight the viewer's pain point.\n"
                    "[REVEAL 5-7.5s]\nReveal the product as the clear answer.\n"
                    "[DEMO 7.5-10s]\nQuick demo of the core feature.\n"
                    "[PROOF 10-12.5s]\nShow a powerful result or stat.\n"
                    "[CTA 12.5-15s]\nVisit us now — limited time offer!"
                )
            return (
                "[HOOK 0-3s]\nCapture attention with a bold statement.\n"
                "[PROBLEM 3-10s]\nHighlight the viewer's pain point.\n"
                "[SOLUTION 10-20s]\nPresent the product as the clear answer.\n"
                "[VALUE 20-26s]\nShow unique benefits and social proof.\n"
                "[CTA 26-30s]\nVisit us now — limited time offer!"
            )
