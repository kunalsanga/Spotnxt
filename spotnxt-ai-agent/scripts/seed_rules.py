import sys
import os
import logging

# Ensure we can import from the parent directory
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from db.session import SessionLocal
from models.learning import RuleDefinition

# Configure Logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def seed_rules():
    """
    Populates the database with initial Meta Ads rules.
    These act as the 'Base Intelligence' before the system starts learning.
    """
    db = SessionLocal()
    try:
        # 1. Define the Standard Rules
        initial_rules = [
            {
                "name": "Audience Fatigue",
                "description": "Ad frequency is too high, meaning the same people see the ad too often.",
                "target_metric": "frequency",
                "operator": ">",
                "default_threshold": 3.5,
                "base_confidence_score": 0.95, # Very high confidence standard rule
            },
            {
                "name": "Weak Creative Hook",
                "description": "Low CTR suggests the image/video is not stopping the scroll.",
                "target_metric": "ctr",
                "operator": "<",
                "default_threshold": 0.8,
                "base_confidence_score": 0.90,
            },
            {
                "name": "High CPM Warning",
                "description": "High cost per 1,000 impressions. Usually indicates narrow audience or high competition.",
                "target_metric": "cpm",
                "operator": ">",
                "default_threshold": 50.0,
                "base_confidence_score": 0.75, # Lower confidence as CPM varies by industry
            },
            {
                "name": "Low ROAS Alert",
                "description": "Return on Ad Spend is below profitability baseline.",
                "target_metric": "roas",
                "operator": "<",
                "default_threshold": 1.5,
                "base_confidence_score": 0.85,
            },
            {
                "name": "Expensive Click (High CPC)",
                "description": "Clicks are too expensive, often due to low relevance score.",
                "target_metric": "cpc",
                "operator": ">",
                "default_threshold": 3.0,
                "base_confidence_score": 0.80,
            }
        ]

        # 2. Insert into DB (Idempotent check)
        logger.info("🌱 Seeding Rules Engine...")
        count = 0
        for rule_data in initial_rules:
            # Check if rule exists to prevent duplicates
            exists = db.query(RuleDefinition).filter_by(name=rule_data["name"]).first()
            if not exists:
                new_rule = RuleDefinition(**rule_data)
                db.add(new_rule)
                count += 1
                logger.info(f"   [+] Added Rule: {rule_data['name']}")
            else:
                logger.info(f"   [.] Skipped (Exists): {rule_data['name']}")

        db.commit()
        logger.info(f"✅ Seeding Complete. Added {count} new rules.")

    except Exception as e:
        logger.error(f"❌ Error seeding rules: {e}")
        db.rollback()
    finally:
        db.close()

if __name__ == "__main__":
    seed_rules()