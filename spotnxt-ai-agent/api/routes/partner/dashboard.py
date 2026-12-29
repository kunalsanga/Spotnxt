# api/routes/partner/dashboard.py
"""
Partner Dashboard Routes.
Provides restricted access to partner's own data: referrals, commissions, earnings, payouts.
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from typing import List

from db.session import get_db
from models.partner import Partner
from services.auth import get_current_partner
from services.partner_commission import commission_service
from schemas.partner.dashboard import (
    PartnerDashboardSummary, ReferralListResponse,
    CommissionListResponse, PayoutItem, PayoutRequestPayload
)

router = APIRouter(prefix="/partner/dashboard", tags=["Partner Dashboard"])


@router.get("/summary", response_model=PartnerDashboardSummary)
def get_dashboard_summary(
    db: Session = Depends(get_db),
    partner: Partner = Depends(get_current_partner)
):
    """
    [PARTNER] Get dashboard summary with stats and earnings.
    This is the main landing page data for the partner portal.
    """
    summary = commission_service.get_partner_summary(db, partner)
    return summary


@router.get("/referrals", response_model=ReferralListResponse)
def get_my_referrals(
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    partner: Partner = Depends(get_current_partner)
):
    """
    [PARTNER] Get list of users referred by this partner.
    Shows limited user info (email, signup date, plan, commission earned).
    """
    return commission_service.get_partner_referrals(db, partner.id, page, limit)


@router.get("/commissions", response_model=CommissionListResponse)
def get_my_commissions(
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    partner: Partner = Depends(get_current_partner)
):
    """
    [PARTNER] Get commission history with per-payment breakdown.
    """
    return commission_service.get_partner_commissions(db, partner.id, page, limit)


@router.get("/payouts", response_model=List[PayoutItem])
def get_my_payouts(
    db: Session = Depends(get_db),
    partner: Partner = Depends(get_current_partner)
):
    """
    [PARTNER] Get payout request history.
    """
    return commission_service.get_partner_payouts(db, partner.id)


@router.post("/payouts/request", response_model=PayoutItem)
def request_payout(
    payload: PayoutRequestPayload,
    db: Session = Depends(get_db),
    partner: Partner = Depends(get_current_partner)
):
    """
    [PARTNER] Request a new payout.
    Validates that the partner has sufficient pending balance.
    """
    # Validate banking details are set
    if payload.method == "bank_transfer":
        if not partner.bank_account_number or not partner.bank_ifsc:
            raise HTTPException(
                status_code=400,
                detail="Please update your bank account details before requesting a payout."
            )
    elif payload.method == "upi":
        if not partner.upi_id:
            raise HTTPException(
                status_code=400,
                detail="Please update your UPI ID before requesting a payout."
            )

    try:
        payout = commission_service.request_payout(db, partner, payload.amount, payload.method)
        db.commit()
        return {
            "id": payout.id,
            "amount": payout.amount,
            "status": payout.status.value if hasattr(payout.status, 'value') else payout.status,
            "payout_method": payout.payout_method,
            "requested_at": str(payout.requested_at) if payout.requested_at else None,
            "processed_at": None,
            "transaction_ref": None,
            "admin_notes": None,
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/earnings-chart")
def get_earnings_chart(
    period: str = Query("monthly", enum=["daily", "weekly", "monthly"]),
    db: Session = Depends(get_db),
    partner: Partner = Depends(get_current_partner)
):
    """
    [PARTNER] Get earnings data for chart visualization.
    Returns earnings grouped by the specified period.
    """
    from sqlalchemy import func, extract
    from models.partner_commission import PartnerCommission
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc)

    if period == "daily":
        # Last 30 days
        start = now - timedelta(days=30)
        results = db.query(
            func.date(PartnerCommission.created_at).label("date"),
            func.sum(PartnerCommission.commission_amount).label("amount")
        ).filter(
            PartnerCommission.partner_id == partner.id,
            PartnerCommission.created_at >= start
        ).group_by(
            func.date(PartnerCommission.created_at)
        ).order_by(
            func.date(PartnerCommission.created_at)
        ).all()

    elif period == "weekly":
        # Last 12 weeks
        start = now - timedelta(weeks=12)
        results = db.query(
            extract("week", PartnerCommission.created_at).label("date"),
            func.sum(PartnerCommission.commission_amount).label("amount")
        ).filter(
            PartnerCommission.partner_id == partner.id,
            PartnerCommission.created_at >= start
        ).group_by(
            extract("week", PartnerCommission.created_at)
        ).order_by(
            extract("week", PartnerCommission.created_at)
        ).all()

    else:  # monthly
        # Last 12 months
        start = now - timedelta(days=365)
        results = db.query(
            func.to_char(PartnerCommission.created_at, 'YYYY-MM').label("date"),
            func.sum(PartnerCommission.commission_amount).label("amount")
        ).filter(
            PartnerCommission.partner_id == partner.id,
            PartnerCommission.created_at >= start
        ).group_by(
            func.to_char(PartnerCommission.created_at, 'YYYY-MM')
        ).order_by(
            func.to_char(PartnerCommission.created_at, 'YYYY-MM')
        ).all()

    return {
        "period": period,
        "data": [
            {"date": str(r.date), "amount": round(float(r.amount), 2)}
            for r in results
        ]
    }
