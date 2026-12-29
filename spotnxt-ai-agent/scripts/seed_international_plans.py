import sys
import os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from sqlalchemy.orm import Session
from sqlalchemy import select

from db.session import SessionLocal
from models.subscription import SubscriptionPlan, PlanTier, BillingCycle

def seed_plans():
    db: Session = SessionLocal()
    try:
        plans = [
            # India Plans (INR)
            {
                "tier": PlanTier.STARTER,
                "billing_cycle": BillingCycle.MONTHLY,
                "name": "Starter (India)",
                "price": 999.0,
                "currency": "INR",
                "credits_included": 500,
                "duration_days": 30,
                "features": [{"name": "Chat AI", "included": True}, {"name": "Basic Audit", "included": True}]
            },
            {
                "tier": PlanTier.GROWTH,
                "billing_cycle": BillingCycle.MONTHLY,
                "name": "Growth (India)",
                "price": 4999.0,
                "currency": "INR",
                "credits_included": 2500,
                "duration_days": 30,
                "features": [{"name": "GPT-5 / Claude", "included": True}, {"name": "Full Audit", "included": True}]
            },
            {
                "tier": PlanTier.ENTERPRISE,
                "billing_cycle": BillingCycle.MONTHLY,
                "name": "Enterprise (India)",
                "price": 9999.0,  # Proxy for Custom / >4999
                "currency": "INR",
                "credits_included": 10000,
                "duration_days": 30,
                "features": [{"name": "All Features", "included": True}]
            },
            
            # International Plans (USD)
            {
                "tier": PlanTier.STARTER,
                "billing_cycle": BillingCycle.MONTHLY,
                "name": "Starter (Intl)",
                "price": 99.0,
                "currency": "USD",
                "credits_included": 500,
                "duration_days": 30,
                "features": [{"name": "Chat AI", "included": True}, {"name": "Basic Audit", "included": True}]
            },
            {
                "tier": PlanTier.GROWTH,
                "billing_cycle": BillingCycle.MONTHLY,
                "name": "Growth (Intl)",
                "price": 299.0,
                "currency": "USD",
                "credits_included": 2500,
                "duration_days": 30,
                "features": [{"name": "GPT-5 / Claude", "included": True}, {"name": "Full Audit", "included": True}]
            },
            {
                "tier": PlanTier.ENTERPRISE,
                "billing_cycle": BillingCycle.MONTHLY,
                "name": "Enterprise (Intl)",
                "price": 999.0, # Proxy for Custom / >299
                "currency": "USD",
                "credits_included": 10000,
                "duration_days": 30,
                "features": [{"name": "All Features", "included": True}]
            }
        ]

        for p_data in plans:
            existing = db.execute(
                select(SubscriptionPlan).where(
                    SubscriptionPlan.tier == p_data["tier"],
                    SubscriptionPlan.currency == p_data["currency"],
                    SubscriptionPlan.billing_cycle == p_data["billing_cycle"]
                )
            ).scalar_one_or_none()

            if existing:
                print(f"Updating existing plan: {p_data['name']}")
                existing.price = p_data["price"]
                existing.name = p_data["name"]
                existing.credits_included = p_data["credits_included"]
                existing.features = p_data["features"]
            else:
                print(f"Inserting new plan: {p_data['name']}")
                new_plan = SubscriptionPlan(**p_data)
                db.add(new_plan)
        
        db.commit()
        print("✅ Successfully seeded International and Indian plans.")

    except Exception as e:
        db.rollback()
        print(f"❌ Error seeding plans: {e}")
    finally:
        db.close()

if __name__ == "__main__":
    seed_plans()
