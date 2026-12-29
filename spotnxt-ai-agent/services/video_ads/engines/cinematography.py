import asyncio
from typing import List, Dict


class CinematographyEngine:
    """Plans camera movement, lens choices and lighting for each storyboard scene.

    Each scene receives a cinematography spec dict. In production this would call
    an LLM to reason about creative direction notes and select the most appropriate
    cinematic treatment per scene.
    """

    # Rotating shot-type catalogue for variety
    _SHOT_TYPES = [
        {"shot": "close-up",        "movement": "static",       "lens": "85mm", "lighting": "soft-key"},
        {"shot": "medium",          "movement": "slow-push-in", "lens": "50mm", "lighting": "3-point"},
        {"shot": "wide",            "movement": "pan-right",    "lens": "24mm", "lighting": "golden-hour"},
        {"shot": "over-shoulder",   "movement": "static",       "lens": "35mm", "lighting": "natural"},
        {"shot": "extreme-close-up","movement": "rack-focus",   "lens": "100mm","lighting": "rim-light"},
    ]

    @classmethod
    async def plan(cls, storyboard: List[Dict]) -> List[Dict]:
        """Assign a cinematography spec to each storyboard scene.

        Args:
            storyboard: List of scene dicts from ``StoryboardPlannerAgent``.
        Returns:
            List of scene dicts extended with a ``cinematography`` key.
        """
        await asyncio.sleep(0.1)
        camera_plan: List[Dict] = []
        for scene in storyboard:
            idx = (scene["scene"] - 1) % len(cls._SHOT_TYPES)
            spec = {**scene, "cinematography": cls._SHOT_TYPES[idx]}
            camera_plan.append(spec)
        return camera_plan
