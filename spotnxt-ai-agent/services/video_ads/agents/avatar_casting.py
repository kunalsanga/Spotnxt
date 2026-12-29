import asyncio
from typing import Dict, List


class AvatarCastingAgent:
    """Selects realistic avatar profiles based on campaign audience metadata.

    In production this would query a Qdrant vector store of pre‑defined avatar
    descriptors, matching them by embedding similarity against the target audience.
    The stub below performs a simple rule‑based selection.
    """

    # Minimal catalogue – replace with Qdrant lookups in production
    _CATALOGUE = [
        {"id": "av_001", "archetype": "professional_male",    "age": "30-40", "region": "urban"},
        {"id": "av_002", "archetype": "young_female",         "age": "18-25", "region": "urban"},
        {"id": "av_003", "archetype": "middle_class_parent",  "age": "35-50", "region": "suburban"},
        {"id": "av_004", "archetype": "school_child",         "age": "8-14",  "region": "any"},
        {"id": "av_005", "archetype": "elderly_woman",        "age": "60+",   "region": "rural"},
        {"id": "av_006", "archetype": "entrepreneur_female",  "age": "25-40", "region": "urban"},
    ]

    @classmethod
    async def select_avatars(cls, audience: Dict) -> List[Dict]:
        """Select avatar profiles matching the supplied audience metadata.

        Args:
            audience: Dict with optional keys: ``age_group``, ``region``,
                ``gender``, ``archetype``.
        Returns:
            A list of avatar profile dicts (at most 3).
        """
        await asyncio.sleep(0.1)  # simulate async query

        region = str(audience.get("region", "")).lower()
        age_group = str(audience.get("age_group", "")).lower()
        gender = str(audience.get("gender", "")).lower()

        scored: List[tuple] = []
        for av in cls._CATALOGUE:
            score = 0
            if region and region in av["region"]:
                score += 2
            if age_group:
                # rough numeric overlap
                av_ages = av["age"].replace("+", "-999").split("-")
                try:
                    lo, hi = int(av_ages[0]), int(av_ages[1])
                    for part in age_group.split("-"):
                        if part.isdigit() and lo <= int(part) <= hi:
                            score += 3
                except (IndexError, ValueError):
                    pass
            if gender and gender in av["archetype"]:
                score += 1
            scored.append((score, av))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [av for _, av in scored[:3]]
