import logging
import asyncio
from datetime import datetime, timedelta
from typing import Dict, Any, Optional
from uuid import UUID

from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError

from db.session import SessionLocal
from models.learning import AgentOutcome, RuleDefinition, KnowledgeVector
from models.recommendation import Recommendation
from services.llm_api import get_embedding
from services.meta.meta_api import MetaAdsService

logger = logging.getLogger(__name__)

class LearningService:
    def __init__(self, db: Session):
        self.db = db
        self.meta_service = MetaAdsService(timeout=30.0)

    async def record_action(self, recommendation_id: UUID, rule_id: Optional[int], current_metrics: Dict[str, Any]) -> AgentOutcome:
        """Phase 1: Record the 'Before' snapshot immediately."""
        try:
            outcome = AgentOutcome(
                recommendation_id=recommendation_id, # Now accepts UUID
                rule_applied_id=rule_id,
                metrics_before=current_metrics,
                applied_at=datetime.utcnow(),
                did_improve=None
            )
            self.db.add(outcome)
            self.db.commit()
            self.db.refresh(outcome)
            return outcome
        except SQLAlchemyError as e:
            self.db.rollback()
            logger.error(f"Failed to record action snapshot: {e}")
            raise e

    async def verify_outcomes(self, attribution_days: int = 7):
        """Phase 2: The 'Check-Up'."""
        cutoff_date = datetime.utcnow() - timedelta(days=attribution_days)
        
        pending_outcomes = self.db.query(AgentOutcome).filter(
            AgentOutcome.did_improve.is_(None),
            AgentOutcome.applied_at <= cutoff_date
        ).all()

        if not pending_outcomes:
            logger.info("No pending outcomes to verify today.")
            return

        logger.info(f"🔍 Verifying {len(pending_outcomes)} pending outcomes...")
        tasks = [self._evaluate_single_outcome(outcome) for outcome in pending_outcomes]
        await asyncio.gather(*tasks)

    async def _evaluate_single_outcome(self, outcome: AgentOutcome):
        """Internal logic to compare Before vs After."""
        try:
            rec = self.db.query(Recommendation).get(outcome.recommendation_id)
            if not rec: 
                return

            # --- FIX: Extract ID from target_entity JSON ---
            # Your model stores it like: {"id": "123", "type": "campaign", ...}
            target = rec.target_entity or {}
            entity_id = target.get('id')
            
            if not entity_id:
                logger.warning(f"Skipping Outcome {outcome.id}: No ID found in target_entity JSON.")
                return

            # Fetch last 3 days of data
            insights = await self.meta_service.get_campaign_daily_insights(
                campaign_id=entity_id, 
                access_token="SYSTEM_ACCESS_TOKEN" 
            )
            
            if not insights:
                logger.warning(f"No insights found for entity {entity_id}")
                return

            current_metrics = self._average_insights(insights)

            # Compare & Verdict
            improvement_score = self._calculate_improvement(outcome.metrics_before, current_metrics)
            is_success = improvement_score > 0.05 

            # Update DB
            outcome.metrics_after_7d = current_metrics
            outcome.did_improve = is_success
            outcome.percent_improvement = improvement_score
            
            if is_success:
                # Use 'reasoning' from your model as the context text
                await self._reinforce_knowledge(outcome, rec.reasoning or "Optimization Action")
            else:
                self._penalize_rule(outcome)
            
            self.db.commit()

        except Exception as e:
            logger.error(f"Error evaluating outcome {outcome.id}: {e}")
            self.db.rollback()

    def _average_insights(self, insights: list) -> Dict:
        if not insights: return {}
        total_spend = sum(float(i.get('spend', 0)) for i in insights)
        total_roas = sum(float(i.get('roas', 0)) for i in insights)
        return {"spend": total_spend, "roas": total_roas / len(insights) if len(insights) > 0 else 0}

    def _calculate_improvement(self, before: Dict, after: Dict) -> float:
        try:
            b_roas = float(before.get('roas', 0))
            a_roas = float(after.get('roas', 0))
            if b_roas > 0:
                return (a_roas - b_roas) / b_roas
            return 0.0
        except:
            return 0.0

    async def _reinforce_knowledge(self, outcome: AgentOutcome, context_text: str):
        if outcome.rule_applied_id:
            rule = self.db.query(RuleDefinition).get(outcome.rule_applied_id)
            if rule:
                rule.base_confidence_score = min(0.99, rule.base_confidence_score + 0.02)

        insight_text = f"Strategy: {context_text}. Result: {outcome.percent_improvement:.1%} improvement."
        vector = await get_embedding(insight_text)
        
        if vector:
            kv = KnowledgeVector(
                insight_text=insight_text,
                embedding=vector,
                outcome_score=outcome.percent_improvement,
                industry="General"
            )
            self.db.add(kv)

    def _penalize_rule(self, outcome: AgentOutcome):
        if outcome.rule_applied_id:
            rule = self.db.query(RuleDefinition).get(outcome.rule_applied_id)
            if rule:
                rule.base_confidence_score = max(0.1, rule.base_confidence_score - 0.02)