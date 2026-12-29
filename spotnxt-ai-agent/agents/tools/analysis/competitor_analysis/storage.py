# agents/tools/analysis/competitor_analysis/storage.py

import json
import logging
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert

# CORRECTION: Import from the NEW separate session file
from db.competitor_session import get_competitor_db
from models.competitor_intelligence import CompetitorAd

logger = logging.getLogger(__name__)

class CompetitorStorage:
    
    async def save_fingerprint(self, raw_ad: dict, fingerprint: dict):
        """
        Saves structured ad data to the SEPARATE Competitor DB.
        """
        try:
            # We use the async generator dependency manually here
            async for session in get_competitor_db():
                # 1. Check if ad exists
                result = await session.execute(
                    select(CompetitorAd).where(CompetitorAd.ad_id == raw_ad['id'])
                )
                existing_ad = result.scalar_one_or_none()

                if not existing_ad:
                    # 2. Create new record
                    new_ad = CompetitorAd(
                        ad_id=raw_ad['id'],
                        industry=fingerprint.get("industry", "General"),
                        objective=fingerprint.get("objective", "General"),
                        fingerprint_json=fingerprint,
                        start_date=raw_ad.get("ad_creation_time"),
                        days_active=raw_ad.get("days_active", 0)
                    )
                    session.add(new_ad)
                    logger.info(f"Generated new intelligence record for Ad ID: {raw_ad['id']}")
                else:
                    # 3. Update longevity if we see it again
                    existing_ad.days_active = raw_ad.get("days_active", existing_ad.days_active)
                    logger.info(f"Updated longevity for Ad ID: {raw_ad['id']}")
                
                await session.commit()
                
        except Exception as e:
            logger.error(f"Failed to save fingerprint: {e}")
            raise

    async def get_winning_patterns(self, industry: str, objective: str, limit: int = 3):
        """
        Retrieves context from the SEPARATE Competitor DB.
        """
        try:
            async for session in get_competitor_db():
                query = select(CompetitorAd.fingerprint_json)\
                    .where(CompetitorAd.industry == industry)\
                    .where(CompetitorAd.objective == objective)\
                    .order_by(CompetitorAd.days_active.desc())\
                    .limit(limit) # Sort by longest running (Proven Winners)
                
                result = await session.execute(query)
                rows = result.scalars().all()
                
                output = [json.dumps(row, indent=2) for row in rows]
                return "\n---\n".join(output) if output else "No historical winning patterns found."
                
        except Exception as e:
            logger.error(f"Failed to retrieve patterns: {e}")
            return "Error retrieving competitor patterns."