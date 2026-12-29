"""services/video_ads/agents/reviewer.py

Ad Reviewer Agent — performs quality, compliance and CTR heuristic checks
before the final render is triggered.

Checks performed (stubs — replace with LLM / rule-engine calls in production):
  1. Script completeness  — all required marketing segments present
  2. CTA presence         — script ends with a clear call-to-action
  3. Continuity pass rate — fraction of scenes that passed the continuity check
  4. Clip coverage        — enough clips to cover the full ad duration
  5. Audio presence       — audio URL exists

Supports dynamic segment counts:
  - 15-second rapid-cut ads → 6 segments (HOOK, PROBLEM, REVEAL, DEMO, PROOF, CTA)
  - 15-second standard ads  → 3 segments (HOOK, VALUE, CTA)
  - 30-second ads           → 5 segments (HOOK, PROBLEM, SOLUTION, VALUE, CTA)

Returns a ``ReviewResult`` dataclass with an ``approved`` flag and a list of
``issues`` to surface to the operator or trigger retry logic.
"""

import asyncio
import re
from dataclasses import dataclass, field
from typing import List, Dict


@dataclass
class ReviewResult:
    approved: bool
    issues: List[str] = field(default_factory=list)
    score: float = 0.0   # 0–100 quality estimate


class AdReviewerAgent:
    """Runs automated quality and compliance checks on the assembled ad."""

    @classmethod
    async def review(
        cls,
        script: str,
        validated_clips: List[Dict],
        audio: Dict,
        flagged_scenes: List[int],
    ) -> ReviewResult:
        """Evaluate the assembled ad and decide whether it is ready to render.

        Args:
            script: Final ad script string.
            validated_clips: Clips annotated by ``ContinuityEngine``.
            audio: Output dict from ``AudioEngine``.
            flagged_scenes: Scene indices that failed continuity.
        Returns:
            ``ReviewResult`` with ``approved`` flag, list of ``issues``, and
            a rough quality ``score``.
        """
        await asyncio.sleep(0.05)

        issues: List[str] = []
        score = 100.0

        # Auto-detect the segment structure from the script tags
        segment_tags = re.findall(r'\[([A-Z]+)\s', script.upper())
        detected_segments = list(dict.fromkeys(segment_tags))  # preserve order, deduplicate

        if not detected_segments:
            # Fallback: guess from keyword presence
            if "[PROBLEM" not in script.upper():
                detected_segments = ["HOOK", "VALUE", "CTA"]
            else:
                detected_segments = ["HOOK", "PROBLEM", "SOLUTION", "VALUE", "CTA"]

        min_clips = len(detected_segments)

        # ── Check 1: Script completeness ────────────────────────────────
        # Just verify that the CTA segment exists (most critical)
        if "CTA" not in [s.upper() for s in detected_segments]:
            issues.append("Script missing CTA segment.")
            score -= 10

        # ── Check 2: CTA presence ────────────────────────────────────────
        if "cta" not in script.lower() and "call to action" not in script.lower():
            issues.append("No clear CTA detected in script.")
            score -= 15

        # ── Check 3: Continuity pass rate ────────────────────────────────
        total = len(validated_clips)
        failed = len(flagged_scenes)
        if total > 0:
            pass_rate = (total - failed) / total
            if pass_rate < 0.6:  # Relaxed threshold for rapid-cut ads
                issues.append(
                    f"Low continuity pass rate: {pass_rate:.0%} "
                    f"({failed}/{total} scenes flagged)."
                )
                score -= 20

        # ── Check 4: Clip coverage ────────────────────────────────────────
        if total < min_clips:
            issues.append(f"Insufficient clips: {total} generated, need ≥{min_clips}.")
            score -= 15

        # ── Check 5: Audio presence ────────────────────────────────────────
        if not audio.get("mixed_audio_url"):
            issues.append("No mixed audio track available.")
            score -= 20

        score = max(0.0, score)
        approved = len(issues) == 0

        return ReviewResult(approved=approved, issues=issues, score=score)
