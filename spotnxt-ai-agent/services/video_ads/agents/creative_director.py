"""services/video_ads/agents/creative_director.py

Creative Director Agent — converts raw campaign input into a structured
creative brief using the project's existing Azure OpenAI LLM service.
"""

import logging
from typing import Dict

from services.llm import LLMService

logger = logging.getLogger(__name__)

# System persona for the Creative Director
_SYSTEM_PROMPT = """You are an expert Creative Director at a world-class advertising agency known for producing
Apple-quality, emotionally powerful TV commercials for the Indian market.

Your job is to transform raw campaign briefs into highly structured creative briefs
that guide the entire production team (script writers, storyboard artists, voice actors, video editors).

A creative brief must always include:
1. Campaign Title
2. Core Message (one punchy sentence — not a tagline, a FEELING)
3. Target Audience (demographics + psychographics + daily frustrations + aspirations)
4. Emotional Arc (the emotional journey: e.g., frustration → curiosity → wonder → confidence)
5. Visual Style (specific cinematic direction: colour palette, lighting style, camera movements, reference films/ads)
6. Key Differentiator (why this brand wins — be SPECIFIC, not generic)
7. Cultural Context (region-specific language, cultural references, local behaviours, festivals, aesthetics)
8. Audio Direction (voice tone, music mood, sound design notes)
9. Duration & Pacing (e.g., '15-second rapid-cut TV commercial — 6 shots, ~2.5s each')

Be vivid, specific, and emotionally intelligent. Output plain text, no markdown."""


class CreativeDirectorAgent:
    """Converts a raw campaign request dict into a structured creative brief."""

    @staticmethod
    async def generate_brief(request_data: Dict) -> str:
        """Call the LLM to produce a creative brief.

        Args:
            request_data: Dict with keys ``title``, ``brief``, ``audience``.
        Returns:
            A formatted creative brief string.
        """
        title    = request_data.get("title", "Untitled Campaign")
        brief    = request_data.get("brief", "No brief provided.")
        audience = request_data.get("audience", {})
        language = request_data.get("language", "english")
        audience_str = ", ".join(f"{k}: {v}" for k, v in audience.items()) or "general audience"

        user_prompt = (
            f"Campaign Title: {title}\n"
            f"Raw Brief: {brief}\n"
            f"Target Audience: {audience_str}\n"
            f"Target Language: {language}\n\n"
            "Generate a detailed creative brief following the 9-point structure.\n"
            "Make the Cultural Context section deeply specific to the target region — "
            "reference local habits, landmarks, cultural touchpoints, and communication style."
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
            logger.error("CreativeDirectorAgent LLM call failed: %s", exc)
            # Graceful fallback — return a structured stub so downstream agents continue
            return (
                f"Campaign Title: {title}\n"
                f"Core Brief: {brief}\n"
                f"Target Audience: {audience_str}\n"
                "Emotional Tone: Inspiring\n"
                "Visual Style: Cinematic, warm palette\n"
                "Key Differentiator: Best-in-class quality\n"
                "Cultural Context: Universal"
            )
