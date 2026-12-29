# services/partner_commission.py
"""
Commission Engine for the Channel Partner Program.

Responsibilities:
  - Calculate and record commissions when a referred user makes a payment
  - Validate commission eligibility (partner active, duration valid)
  - Provide earnings summaries for both admin and partner dashboards
  - Handle payout requests and processing
"""
import uuid
import string
import random
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, List

from sqlalchemy.orm import Session
from sqlalchemy import func, desc

from models.partner import Partner, PartnerStatus
from models.partner_commission import PartnerCommission, CommissionStatus
from models.partner_payout import PartnerPayout, PayoutStatus
from models.payment import Payment
from models.user import User

logger = logging.getLogger(__name__)


class PartnerCommissionService:
    """Core service for all partner commission operations."""

    # ──────────────────────────────────────────────
    # Referral Code Generation
    # ──────────────────────────────────────────────
    def generate_referral_code(self, partner_name: str) -> str:
        """Generate a unique referral code like PTR-JOHN-X8K2."""
        slug = partner_name.strip().upper().replace(" ", "-")[:10]
        suffix = ''.join(random.choices(string.ascii_uppercase + string.digits, k=4))
        return f"PTR-{slug}-{suffix}"

    def build_referral_link(self, referral_code: str, base_url: str) -> str:
        """Build the full referral URL pointing to the backend's cookie-setting redirect endpoint."""
        base_url = base_url.rstrip('/')
        return f"{base_url}/api/auth/partner/refer?code={referral_code}"

    # ──────────────────────────────────────────────
    # Commission Calculation (called on payment success)
    # ──────────────────────────────────────────────
    def calculate_commission(self, db: Session, payment: Payment, user: User) -> Optional[PartnerCommission]:
        """
        Called after every successful payment.
        Checks if the user was referred by a partner and creates a commission record.
        
        Returns the PartnerCommission record if created, None otherwise.
        """
        # 1. Does this user have a partner?
        if not user.partner_id:
            return None

        partner = db.query(Partner).filter(Partner.id == user.partner_id).first()
        if not partner:
            logger.warning(f"User {user.id} has partner_id={user.partner_id} but partner not found.")
            return None

        # 2. Is the partner active?
        if partner.status != PartnerStatus.ACTIVE or not partner.is_active:
            logger.info(f"Skipping commission: Partner {partner.id} is not active.")
            return None

        # 3. Check if commission already exists for this payment (idempotency)
        existing = db.query(PartnerCommission).filter(
            PartnerCommission.payment_id == payment.id
        ).first()
        if existing:
            logger.info(f"Commission already exists for payment {payment.id}.")
            return existing

        # 4. Check commission duration validity
        if not self._is_within_commission_duration(partner, user):
            logger.info(f"Commission duration expired for partner {partner.id} / user {user.id}.")
            return None

        # 5. Calculate commission amount
        payment_amount = payment.amount  # This is the final amount paid
        if partner.commission_type == "percentage":
            commission_amount = payment_amount * (partner.commission_value / 100)
        else:  # fixed
            commission_amount = partner.commission_value

        commission_amount = round(commission_amount, 2)

        if commission_amount <= 0:
            return None

        # 6. Create commission record
        commission = PartnerCommission(
            partner_id=partner.id,
            user_id=user.id,
            payment_id=payment.id,
            payment_amount=payment_amount,
            commission_type=partner.commission_type,
            commission_rate=partner.commission_value,
            commission_amount=commission_amount,
            status=CommissionStatus.APPROVED,  # Auto-approve for now
            approved_at=datetime.now(timezone.utc)
        )
        db.add(commission)

        # 7. Update partner financial totals
        partner.total_earnings = (partner.total_earnings or 0) + commission_amount
        partner.pending_payout = (partner.pending_payout or 0) + commission_amount

        db.flush()
        logger.info(
            f"✅ Commission created: Partner {partner.id} earned ₹{commission_amount} "
            f"from User {user.id} payment of ₹{payment_amount}"
        )
        return commission

    def _is_within_commission_duration(self, partner: Partner, user: User) -> bool:
        """Check if the partner's commission duration is still valid for this user."""
        duration = partner.commission_duration or "lifetime"

        if duration == "lifetime":
            return True

        if not user.created_at:
            return True  # Can't determine, allow it

        user_signup = user.created_at
        now = datetime.now(timezone.utc)

        # Make user_signup timezone-aware if it isn't
        if user_signup.tzinfo is None:
            from datetime import timezone as tz
            user_signup = user_signup.replace(tzinfo=tz.utc)

        duration_map = {
            "one_time": timedelta(days=0),   # Only first payment
            "6_months": timedelta(days=180),
            "12_months": timedelta(days=365),
        }

        max_delta = duration_map.get(duration)
        if max_delta is None:
            return True

        if duration == "one_time":
            # Check if any commission already exists for this partner-user pair
            from db.session import SessionLocal
            existing = (
                SessionLocal()
                .query(PartnerCommission)
                .filter(
                    PartnerCommission.partner_id == partner.id,
                    PartnerCommission.user_id == user.id
                )
                .first()
            )
            return existing is None

        return (now - user_signup) <= max_delta

    # ──────────────────────────────────────────────
    # Partner Dashboard Stats
    # ──────────────────────────────────────────────
    def get_partner_summary(self, db: Session, partner: Partner) -> Dict:
        """Get dashboard summary for a partner."""
        # Referred users count
        total_referrals = db.query(func.count(User.id)).filter(
            User.partner_id == partner.id
        ).scalar() or 0

        active_users = db.query(func.count(User.id)).filter(
            User.partner_id == partner.id,
            User.is_active == True
        ).scalar() or 0

        paid_users = db.query(func.count(User.id)).filter(
            User.partner_id == partner.id,
            User.subscription_active == True
        ).scalar() or 0

        # Earnings this month
        month_start = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        this_month_earnings = db.query(
            func.coalesce(func.sum(PartnerCommission.commission_amount), 0)
        ).filter(
            PartnerCommission.partner_id == partner.id,
            PartnerCommission.created_at >= month_start
        ).scalar() or 0

        # Conversion rate
        conversion_rate = f"{(paid_users / total_referrals * 100):.1f}%" if total_referrals > 0 else "0%"

        return {
            "partner": {
                "id": partner.id,
                "name": partner.name,
                "email": partner.email,
                "referral_code": partner.referral_code,
                "referral_link": partner.referral_link,
                "commission_type": partner.commission_type,
                "commission_value": partner.commission_value,
                "commission_duration": partner.commission_duration,
                "partner_type": partner.partner_type,
            },
            "stats": {
                "total_referrals": total_referrals,
                "active_users": active_users,
                "paid_users": paid_users,
                "conversion_rate": conversion_rate,
            },
            "earnings": {
                "total_earned": round(partner.total_earnings or 0, 2),
                "pending_payout": round(partner.pending_payout or 0, 2),
                "already_paid": round(partner.paid_out or 0, 2),
                "this_month": round(this_month_earnings, 2),
            }
        }

    def get_partner_referrals(self, db: Session, partner_id: int, page: int = 1, limit: int = 20) -> Dict:
        """Get list of users referred by this partner."""
        offset = (page - 1) * limit

        total = db.query(func.count(User.id)).filter(User.partner_id == partner_id).scalar() or 0

        users = db.query(User).filter(
            User.partner_id == partner_id
        ).order_by(desc(User.created_at)).offset(offset).limit(limit).all()

        referrals = []
        for u in users:
            # Get total commission earned from this user
            user_commission = db.query(
                func.coalesce(func.sum(PartnerCommission.commission_amount), 0)
            ).filter(
                PartnerCommission.partner_id == partner_id,
                PartnerCommission.user_id == u.id
            ).scalar() or 0

            referrals.append({
                "user_id": u.id,
                "email": u.email,
                "name": u.full_name or "Unknown",
                "signed_up": str(u.created_at) if u.created_at else None,
                "is_active": u.is_active,
                "is_paid": u.subscription_active,
                "plan": u.plan.name if u.plan else "Free",
                "total_commission": round(user_commission, 2),
            })

        return {
            "referrals": referrals,
            "pagination": {"page": page, "limit": limit, "total": total}
        }

    def get_partner_commissions(self, db: Session, partner_id: int, page: int = 1, limit: int = 20) -> Dict:
        """Get commission history for a partner."""
        offset = (page - 1) * limit

        total = db.query(func.count(PartnerCommission.id)).filter(
            PartnerCommission.partner_id == partner_id
        ).scalar() or 0

        commissions = db.query(PartnerCommission).filter(
            PartnerCommission.partner_id == partner_id
        ).order_by(desc(PartnerCommission.created_at)).offset(offset).limit(limit).all()

        items = []
        for c in commissions:
            user = db.query(User).filter(User.id == c.user_id).first()
            items.append({
                "id": c.id,
                "user_email": user.email if user else "Unknown",
                "user_name": user.full_name if user else "Unknown",
                "payment_amount": c.payment_amount,
                "commission_type": c.commission_type,
                "commission_rate": c.commission_rate,
                "commission_amount": c.commission_amount,
                "status": c.status.value if hasattr(c.status, 'value') else c.status,
                "date": str(c.created_at) if c.created_at else None,
            })

        return {
            "commissions": items,
            "pagination": {"page": page, "limit": limit, "total": total}
        }

    def get_partner_payouts(self, db: Session, partner_id: int) -> List[Dict]:
        """Get payout history for a partner."""
        payouts = db.query(PartnerPayout).filter(
            PartnerPayout.partner_id == partner_id
        ).order_by(desc(PartnerPayout.requested_at)).all()

        return [{
            "id": p.id,
            "amount": p.amount,
            "status": p.status.value if hasattr(p.status, 'value') else p.status,
            "payout_method": p.payout_method,
            "requested_at": str(p.requested_at) if p.requested_at else None,
            "processed_at": str(p.processed_at) if p.processed_at else None,
            "transaction_ref": p.transaction_ref,
            "admin_notes": p.admin_notes,
        } for p in payouts]

    # ──────────────────────────────────────────────
    # Payout Operations
    # ──────────────────────────────────────────────
    def request_payout(self, db: Session, partner: Partner, amount: float, method: str = "bank_transfer") -> PartnerPayout:
        """Partner requests a payout."""
        if amount <= 0:
            raise ValueError("Payout amount must be greater than 0.")
        if amount > (partner.pending_payout or 0):
            raise ValueError(f"Insufficient balance. Available: ₹{partner.pending_payout:.2f}")

        payout = PartnerPayout(
            partner_id=partner.id,
            amount=round(amount, 2),
            status=PayoutStatus.REQUESTED,
            payout_method=method,
        )
        db.add(payout)
        db.flush()

        logger.info(f"Payout requested: Partner {partner.id}, Amount: ₹{amount}")
        return payout

    def process_payout(
        self, db: Session, payout_id: int, admin_id: int,
        action: str = "approve", notes: str = None, transaction_ref: str = None
    ) -> PartnerPayout:
        """Admin approves or rejects a payout."""
        payout = db.query(PartnerPayout).filter(PartnerPayout.id == payout_id).first()
        if not payout:
            raise ValueError("Payout not found.")

        if payout.status not in (PayoutStatus.REQUESTED, PayoutStatus.PROCESSING):
            raise ValueError(f"Payout is already {payout.status.value}.")

        partner = db.query(Partner).filter(Partner.id == payout.partner_id).first()
        if not partner:
            raise ValueError("Partner not found.")

        if action == "approve":
            payout.status = PayoutStatus.COMPLETED
            payout.processed_at = datetime.now(timezone.utc)
            payout.processed_by = admin_id
            payout.admin_notes = notes
            payout.transaction_ref = transaction_ref

            # Deduct from pending, add to paid
            partner.pending_payout = max(0, (partner.pending_payout or 0) - payout.amount)
            partner.paid_out = (partner.paid_out or 0) + payout.amount

            logger.info(f"✅ Payout {payout_id} approved for Partner {partner.id}: ₹{payout.amount}")
        elif action == "reject":
            payout.status = PayoutStatus.REJECTED
            payout.processed_at = datetime.now(timezone.utc)
            payout.processed_by = admin_id
            payout.admin_notes = notes

            logger.info(f"❌ Payout {payout_id} rejected for Partner {partner.id}")
        else:
            raise ValueError(f"Invalid action: {action}")

        db.flush()
        return payout

    # ──────────────────────────────────────────────
    # Admin Dashboard Helpers
    # ──────────────────────────────────────────────
    def get_admin_partner_stats(self, db: Session, partner: Partner) -> Dict:
        """Get real stats for a partner (used by admin routes)."""
        total_referrals = db.query(func.count(User.id)).filter(
            User.partner_id == partner.id
        ).scalar() or 0

        active_users = db.query(func.count(User.id)).filter(
            User.partner_id == partner.id,
            User.is_active == True
        ).scalar() or 0

        paid_users = db.query(func.count(User.id)).filter(
            User.partner_id == partner.id,
            User.subscription_active == True
        ).scalar() or 0

        conversion_rate = f"{(paid_users / total_referrals * 100):.1f}%" if total_referrals > 0 else "0%"

        total_revenue = db.query(
            func.coalesce(func.sum(PartnerCommission.commission_amount), 0)
        ).filter(
            PartnerCommission.partner_id == partner.id
        ).scalar() or 0

        return {
            "signups": total_referrals,
            "activated": active_users,
            "paid": paid_users,
            "conversion": conversion_rate,
            "revenue": f"₹{total_revenue:,.0f}",
        }

    def get_all_payout_requests(self, db: Session, status_filter: str = None) -> List[Dict]:
        """Admin view: Get all payout requests across all partners."""
        query = db.query(PartnerPayout).order_by(desc(PartnerPayout.requested_at))

        if status_filter:
            query = query.filter(PartnerPayout.status == status_filter)

        payouts = query.all()
        results = []
        for p in payouts:
            partner = db.query(Partner).filter(Partner.id == p.partner_id).first()
            results.append({
                "id": p.id,
                "partner_id": p.partner_id,
                "partner_name": partner.name if partner else "Unknown",
                "partner_email": partner.email if partner else "Unknown",
                "amount": p.amount,
                "status": p.status.value if hasattr(p.status, 'value') else p.status,
                "payout_method": p.payout_method,
                "requested_at": str(p.requested_at) if p.requested_at else None,
                "processed_at": str(p.processed_at) if p.processed_at else None,
                "transaction_ref": p.transaction_ref,
                "admin_notes": p.admin_notes,
            })
        return results


# Singleton instance
commission_service = PartnerCommissionService()
