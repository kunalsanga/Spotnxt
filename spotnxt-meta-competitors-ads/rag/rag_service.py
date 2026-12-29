"""
Step 6: Aggregate Rollup Computations & Step 7: Dual Retrieval Engine.

Implements Section 3 aggregate rollups and Section 7 exposed retrieval functions:
- retrieve_for_generation(niche, funnel_stage, destination_type, top_k)
- retrieve_for_analysis(competitor_id_or_niche)
"""

import logging
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional
from collections import Counter
from sqlalchemy import select, func, desc, update
from sqlalchemy.ext.asyncio import AsyncSession

from models import (
    CompetitorAdStaging,
    CompetitorRAGVector,
    CompetitorAggregateRollup,
    CompetitorRefreshConfig,
    CompetitorRollupSnapshot,
)
from rag.embeddings import generate_structural_embedding

logger = logging.getLogger("rag_service")


def _to_naive_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


async def compute_and_save_aggregate_rollups(
    db: AsyncSession,
    competitor_id: str,
    niche: str,
) -> Dict[str, Any]:
    """
    Step 6: Computes aggregate rollups per competitor across all tracked ads.
    Appends historical snapshot to competitor_rollup_snapshots table, and computes real
    ad_volume_trend (rising/stable/falling) and measured refresh_cadence_days.
    """
    # Fetch staging ads for this competitor
    stmt = select(CompetitorAdStaging).where(
        CompetitorAdStaging.competitor_id == competitor_id
    )
    res = await db.execute(stmt)
    staging_ads = res.scalars().all()

    total_active = sum(1 for ad in staging_ads if ad.is_active)

    # Fetch RAG vectors for this competitor
    v_stmt = select(CompetitorRAGVector).where(
        CompetitorRAGVector.competitor_id == competitor_id
    )
    v_res = await db.execute(v_stmt)
    vectors = v_res.scalars().all()

    # Pattern frequency calculation
    patterns = [f"{v.hook_type} + {v.visual_style} + {v.offer_structure}" for v in vectors]
    pattern_counter = Counter(patterns)
    total_vectors = len(vectors) if vectors else 1
    pattern_freq = {k: round(v / total_vectors * 100, 1) for k, v in pattern_counter.most_common(10)}

    # Longevity distribution
    tiers = [v.longevity_tier for v in vectors]
    tier_counter = Counter(tiers)
    longevity_dist = {
        "evergreen_pct": round((tier_counter.get("evergreen", 0) / total_vectors) * 100, 1),
        "validated_pct": round((tier_counter.get("validated", 0) / total_vectors) * 100, 1),
        "short_lived_pct": round((tier_counter.get("short_lived_test", 0) / total_vectors) * 100, 1),
    }

    # 1. Append new historical snapshot
    new_snapshot = CompetitorRollupSnapshot(
        competitor_id=competitor_id,
        niche=niche,
        total_active_ads=total_active,
        longevity_distribution=longevity_dist,
        pattern_frequency=pattern_freq,
        calculated_at=datetime.utcnow(),
    )
    db.add(new_snapshot)
    await db.flush()

    # 2. Query historical snapshots to derive real ad_volume_trend & refresh_cadence_days
    snap_stmt = select(CompetitorRollupSnapshot).where(
        CompetitorRollupSnapshot.competitor_id == competitor_id
    ).order_by(desc(CompetitorRollupSnapshot.calculated_at)).limit(10)
    snap_res = await db.execute(snap_stmt)
    past_snapshots = snap_res.scalars().all()

    # Derived ad_volume_trend (comparing current snapshot against prior snapshots)
    volume_trend = "stable"
    if len(past_snapshots) >= 2:
        prev_active = past_snapshots[1].total_active_ads
        if total_active > prev_active + 1 or (prev_active > 0 and (total_active - prev_active) / prev_active >= 0.15):
            volume_trend = "rising"
        elif total_active < prev_active - 1 or (prev_active > 0 and (prev_active - total_active) / prev_active >= 0.15):
            volume_trend = "falling"

    # Derived refresh_cadence_days (measured average time interval between refresh snapshots)
    refresh_cadence_days = 7.0
    if len(past_snapshots) >= 2:
        deltas = []
        for i in range(len(past_snapshots) - 1):
            t1 = _to_naive_utc(past_snapshots[i].calculated_at)
            t2 = _to_naive_utc(past_snapshots[i + 1].calculated_at)
            if t1 and t2:
                diff_days = (t1 - t2).total_seconds() / 86400.0
                if diff_days > 0:
                    deltas.append(diff_days)
        if deltas:
            refresh_cadence_days = round(max(1.0, sum(deltas) / len(deltas)), 1)

    # Compute page metadata & engagement signals
    days_active_list = [ad.days_active for ad in staging_ads if ad.days_active]
    avg_days = sum(days_active_list) / len(days_active_list) if days_active_list else 1.0
    max_days = max(days_active_list) if days_active_list else 1

    page_metadata = {
        "competitor_name": competitor_id,
        "niche": niche,
        "tracked_ads_count": len(staging_ads),
        "total_active_count": total_active,
        "total_snapshots_recorded": len(past_snapshots),
        "last_refreshed_at": datetime.utcnow().isoformat(),
    }

    engagement_signals = {
        "average_days_active": round(avg_days, 1),
        "longest_running_ad_days": max_days,
        "evergreen_ad_count": tier_counter.get("evergreen", 0),
        "volume_momentum_index": round(total_active / max(1, len(staging_ads)), 2),
    }

    # Upsert rollup record
    r_stmt = select(CompetitorAggregateRollup).where(
        CompetitorAggregateRollup.competitor_id == competitor_id
    )
    r_res = await db.execute(r_stmt)
    rollup = r_res.scalar_one_or_none()

    if not rollup:
        rollup = CompetitorAggregateRollup(
            competitor_id=competitor_id,
            niche=niche,
            total_active_ads=total_active,
            ad_volume_trend=volume_trend,
            pattern_frequency=pattern_freq,
            refresh_cadence_days=refresh_cadence_days,
            engagement_signals=engagement_signals,
            page_metadata=page_metadata,
            longevity_distribution=longevity_dist,
        )
        db.add(rollup)
    else:
        rollup.total_active_ads = total_active
        rollup.ad_volume_trend = volume_trend
        rollup.pattern_frequency = pattern_freq
        rollup.refresh_cadence_days = refresh_cadence_days
        rollup.engagement_signals = engagement_signals
        rollup.page_metadata = page_metadata
        rollup.longevity_distribution = longevity_dist
        rollup.last_calculated_at = datetime.utcnow()

    await db.commit()
    logger.info(f"✅ Recomputed aggregate rollups for competitor '{competitor_id}': {total_active} active ads, trend='{volume_trend}', cadence={refresh_cadence_days}d.")
    return {
        "competitor_id": competitor_id,
        "total_active_ads": total_active,
        "ad_volume_trend": volume_trend,
        "refresh_cadence_days": refresh_cadence_days,
        "pattern_frequency": pattern_freq,
        "longevity_distribution": longevity_dist,
        "engagement_signals": engagement_signals,
        "page_metadata": page_metadata,
    }


async def retrieve_for_generation(
    db: AsyncSession,
    niche: Optional[str] = None,
    funnel_stage: Optional[str] = None,
    destination_type: Optional[str] = None,
    query_text: Optional[str] = None,
    top_k: int = 5,
) -> List[Dict[str, Any]]:
    """
    Step 7 Retrieval Function 1:
    Vector similarity search against structural pattern vectors, filtered by metadata.
    Returns top 5-10 structural pattern matches for campaign creation.
    """
    stmt = select(CompetitorRAGVector).where(CompetitorRAGVector.is_active == True)

    if niche:
        stmt = stmt.where(CompetitorRAGVector.niche.ilike(f"%{niche}%"))
    if funnel_stage:
        stmt = stmt.where(CompetitorRAGVector.funnel_stage_inference == funnel_stage)
    if destination_type:
        stmt = stmt.where(CompetitorRAGVector.destination_type == destination_type)

    if query_text:
        query_vec = generate_structural_embedding(query_text)
        # Cosine distance ordering with pgvector
        stmt = stmt.order_by(CompetitorRAGVector.embedding.cosine_distance(query_vec))
    else:
        stmt = stmt.order_by(desc(CompetitorRAGVector.created_at))

    stmt = stmt.limit(top_k)
    res = await db.execute(stmt)
    vectors = res.scalars().all()

    matches = []
    for v in vectors:
        matches.append({
            "ad_id": v.ad_id,
            "competitor_id": v.competitor_id,
            "niche": v.niche,
            "hook_type": v.hook_type,
            "emotional_angle": v.emotional_angle,
            "offer_structure": v.offer_structure,
            "visual_style": v.visual_style,
            "pacing_structure": v.pacing_structure,
            "copy_tone": v.copy_tone,
            "funnel_stage_inference": v.funnel_stage_inference,
            "destination_type": v.destination_type,
            "longevity_tier": v.longevity_tier,
            "structural_summary_text": v.structural_summary_text,
        })
    return matches


async def retrieve_for_analysis(
    db: AsyncSession,
    competitor_id_or_niche: str,
) -> Dict[str, Any]:
    """
    Step 7 Retrieval Function 2:
    Structured query against metadata store + aggregate rollups table.
    Returns aggregate pattern/trend data.
    """
    # Check rollups first
    stmt = select(CompetitorAggregateRollup).where(
        (CompetitorAggregateRollup.competitor_id.ilike(competitor_id_or_niche)) |
        (CompetitorAggregateRollup.niche.ilike(competitor_id_or_niche))
    ).limit(5)

    res = await db.execute(stmt)
    rollups = res.scalars().all()

    if rollups:
        items = []
        for r in rollups:
            # Fetch recent snapshots
            snap_stmt = select(CompetitorRollupSnapshot).where(
                CompetitorRollupSnapshot.competitor_id == r.competitor_id
            ).order_by(desc(CompetitorRollupSnapshot.calculated_at)).limit(5)
            snap_res = await db.execute(snap_stmt)
            snaps = snap_res.scalars().all()

            snapshots_history = [
                {
                    "total_active_ads": s.total_active_ads,
                    "longevity_distribution": s.longevity_distribution,
                    "calculated_at": s.calculated_at.isoformat() if s.calculated_at else None,
                }
                for s in snaps
            ]

            items.append({
                "competitor_id": r.competitor_id,
                "niche": r.niche,
                "total_active_ads": r.total_active_ads,
                "ad_volume_trend": r.ad_volume_trend,
                "pattern_frequency": r.pattern_frequency,
                "refresh_cadence_days": r.refresh_cadence_days,
                "longevity_distribution": r.longevity_distribution,
                "engagement_signals": r.engagement_signals,
                "page_metadata": r.page_metadata,
                "snapshots_history": snapshots_history,
                "last_calculated_at": r.last_calculated_at.isoformat() if r.last_calculated_at else None,
            })
        return {"query": competitor_id_or_niche, "status": "success", "results": items}

    return {
        "query": competitor_id_or_niche,
        "status": "no_results",
        "results": [],
        "message": f"No aggregate rollups computed yet for '{competitor_id_or_niche}'."
    }
