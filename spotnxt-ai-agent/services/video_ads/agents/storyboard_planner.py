"""services/video_ads/agents/storyboard_planner.py

Storyboard Planner Agent — converts the ad script into a structured
storyboard where each segment maps to exactly one cinematic scene.

Supports dynamic scene counts:
  - 15-second ads → 6 rapid-cut scenes (~2.5s each)
  - 30-second ads → 5 standard scenes
"""

import json
import logging
import re
from typing import List

from services.llm import LLMService

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = """You are an award-winning TV commercial director known for crafting visually stunning, 
emotionally powerful advertisements that look like short films.

You receive an ad script and break it into cinematic scenes. Each scene MUST feel like a REAL FILM SHOT
— not a stock photo description.

DIRECTING RULES:
1. CAMERA VARIETY — Never repeat the same camera setup in consecutive scenes:
   - Scene 1: Extreme close-up (eyes, fingers, screen)
   - Scene 2: Wide establishing shot (office, city, space)
   - Scene 3: Over-the-shoulder or POV
   - Scene 4: Tracking shot or dolly move
   - Scene 5: Macro detail (button press, graph spike)
   - Scene 6: Hero/beauty shot (product floating, logo reveal)

2. LIGHTING — Specify lighting for mood:
   "Cool blue neon glow from multiple monitor screens"
   NOT "office lighting"

3. MOTION — Every scene must have IMPLIED MOVEMENT:
   "Camera slowly pushes in toward the glowing dashboard"
   NOT "A person sits at a desk"

4. CULTURALLY SPECIFIC — If the script references a specific region (Tamil Nadu, Mumbai, etc.),
   the visuals should reflect LOCAL environments, skin tones, clothing, and spaces.

Return ONLY a valid JSON array. Each element must have these keys:
  "scene"          : integer (1, 2, 3...)
  "segment"        : string  (e.g., HOOK, PROBLEM, REVEAL — from the script tag)
  "description"    : string  (what the camera sees — vivid, cinematic, with camera movement)
  "supertext"      : string  (on-screen text/supers — 3-5 words max)
  "action"         : string  (what characters are doing — 1 sentence)
  "cinematography" : object  {"shot": "extreme close-up", "lens": "85mm", "lighting": "cool blue neon"}

No markdown. No explanation. Output only the raw JSON array."""


class StoryboardPlannerAgent:
    """Converts an ad script into a JSON-structured storyboard."""

    @staticmethod
    async def plan_storyboard(script: str) -> List[dict]:
        """Generate a structured storyboard from the script.

        Automatically detects the number of segments from the script tags.

        Args:
            script: The marketing script with segment tags.
        Returns:
            A list of scene dicts (one per segment).
        """
        user_prompt = f"Script:\n{script}\n\nGenerate the storyboard JSON array."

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
            raw = response.choices[0].message.content.strip()
            # Strip any accidental markdown code fences
            raw = re.sub(r"```[a-z]*", "", raw).strip().strip("`")
            return json.loads(raw)
        except Exception as exc:
            logger.error("StoryboardPlannerAgent failed: %s", exc)
            # Deterministic fallback — extract segment labels from the script
            return _fallback_storyboard(script)


def _fallback_storyboard(script: str) -> List[dict]:
    """Build a deterministic storyboard by extracting [SEGMENT] tags from the script."""
    # Find all segment tags like [HOOK 0-2.5s], [PROBLEM 2.5-5s], etc.
    tag_pattern = re.compile(r'\[([A-Z]+)\s')
    segments = tag_pattern.findall(script)

    if not segments:
        # Very basic fallback
        segments = ["HOOK", "PROBLEM", "SOLUTION", "VALUE", "CTA"]

    lines = [l.strip() for l in script.split("\n") if l.strip() and not l.strip().startswith("[")]

    return [
        {
            "scene":       i + 1,
            "segment":     seg,
            "description": lines[i] if i < len(lines) else f"Scene {i+1} visual.",
            "supertext":   "",
            "action":      "Characters deliver the message naturally.",
        }
        for i, seg in enumerate(segments)
    ]
