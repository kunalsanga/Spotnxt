"""Coordinates ad intelligence, Laya decisions, and idempotent persistence."""
import logging
from typing import Any, Dict, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from models import CompetitorAdStaging, LayaAdDecision
from services.laya_service import LayaService

logger = logging.getLogger("laya.decisions")


def ad_decision_input(ad: CompetitorAdStaging) -> Dict[str, Any]:
    """Use already computed staging intelligence; do not recalculate scores."""
    return {
        "brand": ad.competitor_id,
        "ad_id": ad.ad_id,
        "days_running": ad.days_running or ad.days_active,
        "creative_reuse_count": ad.creative_reuse_count,
        "platforms": ad.platforms,
        "platform_count": ad.platform_count,
        "estimated_spend": ad.estimated_spend,
        "estimated_reach": ad.estimated_reach,
        "actual_spend_range": ad.actual_spend,
        "actual_reach_range": ad.actual_reach,
        "existing_signal_score": ad.high_signal_score,
        "signal_reasons": ad.signal_reasons,
        "advertiser_active_ad_count": ad.advertiser_active_ad_count,
        "page_name": ad.page_name,
        "primary_text": ad.ad_copy_text,
        "headline": ad.headline,
        "description": ad.description,
        "cta": ad.cta_type,
        "media_type": ad.media_type,
        "destination_type": ad.destination_type,
    }


def serialize_decision(row: LayaAdDecision) -> Dict[str, Any]:
    return {
        "ad_id": row.ad_id,
        "brand": row.brand,
        "priority": row.priority,
        "investigate": row.investigate,
        "creative_strategy": row.creative_strategy,
        "decision_score": row.decision_score,
        "confidence": row.confidence,
        "model": row.model,
        "latency_ms": row.latency_ms,
        "gpt_rag_eligible": row.gpt_rag_eligible,
        "decision_type": "AI-derived; not Meta-confirmed performance",
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


async def analyze_and_store(db: AsyncSession, ad: CompetitorAdStaging,
                            service: Optional[LayaService] = None) -> Dict[str, Any]:
    service = service or LayaService()
    decision = await service.analyze(ad_decision_input(ad))
    eligible = bool(settings.LAYA_GPT_RAG_ROUTING_ENABLED and (decision.investigate or decision.priority == "high"))
    result = await db.execute(select(LayaAdDecision).where(LayaAdDecision.ad_id == ad.ad_id))
    row = result.scalar_one_or_none()
    values = {
        "brand": ad.competitor_id,
        "priority": decision.priority,
        "investigate": decision.investigate,
        "creative_strategy": decision.creative_strategy,
        "decision_score": decision.decision_score,
        "confidence": decision.confidence,
        "model": decision.model,
        "latency_ms": decision.latency_ms,
        "gpt_rag_eligible": eligible,
    }
    if row is None:
        row = LayaAdDecision(ad_id=ad.ad_id, **values)
        db.add(row)
    else:
        for key, value in values.items():
            setattr(row, key, value)
    await db.commit()
    await db.refresh(row)
    logger.info("Stored Laya decision ad_id=%s priority=%s investigate=%s", ad.ad_id, row.priority, row.investigate)
    return serialize_decision(row)
