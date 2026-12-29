# api/routes/admin/partners.py
"""
Admin Partner Management Routes.
Full CRUD for channel partners with real data, commission configuration,
and payout management.
"""
from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from typing import List, Optional

from db.session import get_async_db
from models.partner import Partner, PartnerStatus
from models.partner_commission import PartnerCommission
from models.partner_payout import PartnerPayout, PayoutStatus
from models.user import User
from models.admin import AdminUser
from services.auth import get_current_admin_user_async
from services.partner_commission import commission_service
from utils.security import get_password_hash
from config import settings
from pydantic import BaseModel, EmailStr, ConfigDict

router = APIRouter(prefix="/admin/partners", tags=["Admin Partners"])


# ── Schemas ──────────────────────────────────────────────────────────────

class PartnerCreate(BaseModel):
    name: str
    email: EmailStr
    phone: Optional[str] = None
    company_name: Optional[str] = None
    partner_type: str = "individual"
    commission_type: str = "percentage"       # "percentage" or "fixed"
    commission_value: float = 10.0
    commission_duration: str = "lifetime"     # "one_time", "6_months", "12_months", "lifetime"
    password: Optional[str] = None            # If not provided, a default is set


class PartnerUpdate(BaseModel):
    name: Optional[str] = None
    phone: Optional[str] = None
    company_name: Optional[str] = None
    partner_type: Optional[str] = None
    commission_type: Optional[str] = None
    commission_value: Optional[float] = None
    commission_duration: Optional[str] = None
    status: Optional[PartnerStatus] = None


class PartnerResponse(BaseModel):
    id: int
    name: str
    email: str
    phone: Optional[str] = None
    company_name: Optional[str] = None
    partner_type: Optional[str] = None
    status: PartnerStatus
    joined_at: Optional[str] = None
    referral_code: Optional[str] = None
    referral_link: Optional[str] = None
    commission_type: str = "percentage"
    commission_value: float = 10.0
    commission_duration: str = "lifetime"
    # Stats (computed)
    signups: int = 0
    activated: int = 0
    paid: int = 0
    conversion: str = "0%"
    revenue: str = "₹0"
    total_earnings: float = 0
    pending_payout: float = 0
    paid_out: float = 0

    model_config = ConfigDict(from_attributes=True)


class PartnerSummary(BaseModel):
    totalPartners: int
    activePartners: int
    totalSignups: int
    totalRevenue: str
    totalPendingPayouts: str


class PartnersListResponse(BaseModel):
    partners: List[PartnerResponse]
    summary: PartnerSummary


class PayoutRecord(BaseModel):
    id: int
    partner_id: int
    partner_name: str
    partner_email: str
    amount: float
    status: str
    payout_method: Optional[str] = None
    requested_at: Optional[str] = None
    processed_at: Optional[str] = None
    transaction_ref: Optional[str] = None
    admin_notes: Optional[str] = None


class PayoutAction(BaseModel):
    action: str = "approve"   # "approve" or "reject"
    notes: Optional[str] = None
    transaction_ref: Optional[str] = None


# ── Routes ───────────────────────────────────────────────────────────────

@router.get("", response_model=PartnersListResponse)
async def list_partners(
    search: Optional[str] = None,
    status_filter: Optional[str] = Query(None, alias="status"),
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] List all partners with real stats and summary.
    """
    query = select(Partner)

    if search:
        query = query.where(
            Partner.name.ilike(f"%{search}%") | Partner.email.ilike(f"%{search}%")
        )

    if status_filter:
        query = query.where(Partner.status == status_filter)

    result = await db.execute(query)
    partners = result.scalars().all()

    partner_list = []
    total_signups = 0
    total_revenue = 0.0
    total_pending = 0.0
    active_count = 0

    for p in partners:
        # Get real stats
        signups_result = await db.execute(
            select(func.count(User.id)).where(User.partner_id == p.id)
        )
        signups = signups_result.scalar() or 0

        paid_result = await db.execute(
            select(func.count(User.id)).where(
                User.partner_id == p.id,
                User.subscription_active == True
            )
        )
        paid = paid_result.scalar() or 0

        active_result = await db.execute(
            select(func.count(User.id)).where(
                User.partner_id == p.id,
                User.is_active == True
            )
        )
        activated = active_result.scalar() or 0

        conversion = f"{(paid / signups * 100):.1f}%" if signups > 0 else "0%"

        partner_list.append(PartnerResponse(
            id=p.id,
            name=p.name,
            email=p.email,
            phone=p.phone,
            company_name=p.company_name,
            partner_type=p.partner_type,
            status=p.status,
            joined_at=str(p.joined_at) if p.joined_at else None,
            referral_code=p.referral_code,
            referral_link=p.referral_link,
            commission_type=p.commission_type or "percentage",
            commission_value=p.commission_value or 0,
            commission_duration=p.commission_duration or "lifetime",
            signups=signups,
            activated=activated,
            paid=paid,
            conversion=conversion,
            revenue=f"₹{p.total_earnings or 0:,.0f}",
            total_earnings=p.total_earnings or 0,
            pending_payout=p.pending_payout or 0,
            paid_out=p.paid_out or 0,
        ))

        total_signups += signups
        total_revenue += (p.total_earnings or 0)
        total_pending += (p.pending_payout or 0)
        if p.status == PartnerStatus.ACTIVE:
            active_count += 1

    return PartnersListResponse(
        partners=partner_list,
        summary=PartnerSummary(
            totalPartners=len(partners),
            activePartners=active_count,
            totalSignups=total_signups,
            totalRevenue=f"₹{total_revenue:,.0f}",
            totalPendingPayouts=f"₹{total_pending:,.0f}",
        )
    )


@router.post("", response_model=PartnerResponse, status_code=status.HTTP_201_CREATED)
async def create_partner(
    payload: PartnerCreate,
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Create a new channel partner with commission configuration.
    Generates a unique referral code and link automatically.
    """
    # Check duplicate
    result = await db.execute(select(Partner).where(Partner.email == payload.email))
    existing = result.scalars().first()
    if existing:
        raise HTTPException(status_code=400, detail="Partner with this email already exists.")

    # Generate referral code
    referral_code = commission_service.generate_referral_code(payload.name)
    # Always use backend URL for redirect-based referral tracking
    backend_url = settings.BACKEND_URL or "https://backend.spotnxt.com"
    referral_link = commission_service.build_referral_link(referral_code, backend_url)

    # Set password
    password = payload.password or "Partner@123"
    hashed_pw = get_password_hash(password)

    new_partner = Partner(
        name=payload.name,
        email=payload.email,
        hashed_password=hashed_pw,
        phone=payload.phone,
        company_name=payload.company_name,
        partner_type=payload.partner_type,
        referral_code=referral_code,
        referral_link=referral_link,
        commission_type=payload.commission_type,
        commission_value=payload.commission_value,
        commission_duration=payload.commission_duration,
        status=PartnerStatus.ACTIVE,
        is_active=True,
    )
    db.add(new_partner)
    await db.commit()
    await db.refresh(new_partner)

    return PartnerResponse(
        id=new_partner.id,
        name=new_partner.name,
        email=new_partner.email,
        phone=new_partner.phone,
        company_name=new_partner.company_name,
        partner_type=new_partner.partner_type,
        status=new_partner.status,
        joined_at=str(new_partner.joined_at) if new_partner.joined_at else None,
        referral_code=new_partner.referral_code,
        referral_link=new_partner.referral_link,
        commission_type=new_partner.commission_type,
        commission_value=new_partner.commission_value,
        commission_duration=new_partner.commission_duration,
    )


@router.get("/payouts", response_model=List[PayoutRecord])
async def get_all_payouts(
    status_filter: Optional[str] = Query(None, alias="status"),
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Get all payout requests across all partners.
    """
    query = select(PartnerPayout).order_by(PartnerPayout.requested_at.desc())

    if status_filter:
        query = query.where(PartnerPayout.status == status_filter)

    result = await db.execute(query)
    payouts = result.scalars().all()

    records = []
    for p in payouts:
        partner_result = await db.execute(select(Partner).where(Partner.id == p.partner_id))
        partner = partner_result.scalars().first()

        records.append(PayoutRecord(
            id=p.id,
            partner_id=p.partner_id,
            partner_name=partner.name if partner else "Unknown",
            partner_email=partner.email if partner else "Unknown",
            amount=p.amount,
            status=p.status.value if hasattr(p.status, 'value') else p.status,
            payout_method=p.payout_method,
            requested_at=str(p.requested_at) if p.requested_at else None,
            processed_at=str(p.processed_at) if p.processed_at else None,
            transaction_ref=p.transaction_ref,
            admin_notes=p.admin_notes,
        ))

    return records


@router.post("/payouts/{payout_id}/process")
async def process_payout(
    payout_id: int,
    payload: PayoutAction,
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Approve or reject a partner payout request.
    """
    # We need sync session for the commission service; use a simpler approach here
    payout_result = await db.execute(select(PartnerPayout).where(PartnerPayout.id == payout_id))
    payout = payout_result.scalars().first()

    if not payout:
        raise HTTPException(status_code=404, detail="Payout not found.")

    if payout.status not in (PayoutStatus.REQUESTED, PayoutStatus.PROCESSING):
        raise HTTPException(status_code=400, detail=f"Payout is already {payout.status.value}.")

    partner_result = await db.execute(select(Partner).where(Partner.id == payout.partner_id))
    partner = partner_result.scalars().first()
    if not partner:
        raise HTTPException(status_code=404, detail="Partner not found.")

    from datetime import datetime, timezone
    if payload.action == "approve":
        payout.status = PayoutStatus.COMPLETED
        payout.processed_at = datetime.now(timezone.utc)
        payout.processed_by = admin.id
        payout.admin_notes = payload.notes
        payout.transaction_ref = payload.transaction_ref

        partner.pending_payout = max(0, (partner.pending_payout or 0) - payout.amount)
        partner.paid_out = (partner.paid_out or 0) + payout.amount
    elif payload.action == "reject":
        payout.status = PayoutStatus.REJECTED
        payout.processed_at = datetime.now(timezone.utc)
        payout.processed_by = admin.id
        payout.admin_notes = payload.notes
    else:
        raise HTTPException(status_code=400, detail="Invalid action. Use 'approve' or 'reject'.")

    await db.commit()

    return {
        "message": f"Payout {payload.action}d successfully.",
        "payout_id": payout.id,
        "status": payout.status.value if hasattr(payout.status, 'value') else payout.status,
    }


@router.get("/{partner_id}", response_model=PartnerResponse)
async def get_partner_details(
    partner_id: int,
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Get detailed info for a specific partner with real stats.
    """
    result = await db.execute(select(Partner).where(Partner.id == partner_id))
    partner = result.scalars().first()

    if not partner:
        raise HTTPException(status_code=404, detail="Partner not found")

    # Get real stats
    signups_result = await db.execute(
        select(func.count(User.id)).where(User.partner_id == partner.id)
    )
    signups = signups_result.scalar() or 0

    paid_result = await db.execute(
        select(func.count(User.id)).where(
            User.partner_id == partner.id,
            User.subscription_active == True
        )
    )
    paid = paid_result.scalar() or 0

    active_result = await db.execute(
        select(func.count(User.id)).where(
            User.partner_id == partner.id,
            User.is_active == True
        )
    )
    activated = active_result.scalar() or 0

    conversion = f"{(paid / signups * 100):.1f}%" if signups > 0 else "0%"

    return PartnerResponse(
        id=partner.id,
        name=partner.name,
        email=partner.email,
        phone=partner.phone,
        company_name=partner.company_name,
        partner_type=partner.partner_type,
        status=partner.status,
        joined_at=str(partner.joined_at) if partner.joined_at else None,
        referral_code=partner.referral_code,
        referral_link=partner.referral_link,
        commission_type=partner.commission_type or "percentage",
        commission_value=partner.commission_value or 0,
        commission_duration=partner.commission_duration or "lifetime",
        signups=signups,
        activated=activated,
        paid=paid,
        conversion=conversion,
        revenue=f"₹{partner.total_earnings or 0:,.0f}",
        total_earnings=partner.total_earnings or 0,
        pending_payout=partner.pending_payout or 0,
        paid_out=partner.paid_out or 0,
    )


@router.put("/{partner_id}", response_model=PartnerResponse)
async def update_partner(
    partner_id: int,
    payload: PartnerUpdate,
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Update partner details and commission configuration.
    """
    result = await db.execute(select(Partner).where(Partner.id == partner_id))
    partner = result.scalars().first()

    if not partner:
        raise HTTPException(status_code=404, detail="Partner not found")

    if payload.name is not None:
        partner.name = payload.name
    if payload.phone is not None:
        partner.phone = payload.phone
    if payload.company_name is not None:
        partner.company_name = payload.company_name
    if payload.partner_type is not None:
        partner.partner_type = payload.partner_type
    if payload.commission_type is not None:
        partner.commission_type = payload.commission_type
    if payload.commission_value is not None:
        partner.commission_value = payload.commission_value
    if payload.commission_duration is not None:
        partner.commission_duration = payload.commission_duration
    if payload.status is not None:
        partner.status = payload.status
        partner.is_active = (payload.status == PartnerStatus.ACTIVE)

    await db.commit()
    await db.refresh(partner)

    return PartnerResponse(
        id=partner.id,
        name=partner.name,
        email=partner.email,
        phone=partner.phone,
        company_name=partner.company_name,
        partner_type=partner.partner_type,
        status=partner.status,
        joined_at=str(partner.joined_at) if partner.joined_at else None,
        referral_code=partner.referral_code,
        referral_link=partner.referral_link,
        commission_type=partner.commission_type or "percentage",
        commission_value=partner.commission_value or 0,
        commission_duration=partner.commission_duration or "lifetime",
        total_earnings=partner.total_earnings or 0,
        pending_payout=partner.pending_payout or 0,
        paid_out=partner.paid_out or 0,
    )


@router.patch("/{partner_id}/status")
async def toggle_partner_status(
    partner_id: int,
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Activate or deactivate a partner.
    """
    result = await db.execute(select(Partner).where(Partner.id == partner_id))
    partner = result.scalars().first()

    if not partner:
        raise HTTPException(status_code=404, detail="Partner not found")

    # Toggle
    if partner.status == PartnerStatus.ACTIVE:
        partner.status = PartnerStatus.INACTIVE
        partner.is_active = False
        new_status = "deactivated"
    else:
        partner.status = PartnerStatus.ACTIVE
        partner.is_active = True
        new_status = "activated"

    await db.commit()

    return {
        "message": f"Partner {partner.name} has been {new_status}.",
        "partner_id": partner.id,
        "status": partner.status.value,
    }


@router.get("/{partner_id}/referrals")
async def get_partner_referrals(
    partner_id: int,
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Get all users referred by a specific partner.
    """
    # Verify partner exists
    partner_result = await db.execute(select(Partner).where(Partner.id == partner_id))
    partner = partner_result.scalars().first()
    if not partner:
        raise HTTPException(status_code=404, detail="Partner not found")

    offset = (page - 1) * limit

    total_result = await db.execute(
        select(func.count(User.id)).where(User.partner_id == partner_id)
    )
    total = total_result.scalar() or 0

    users_result = await db.execute(
        select(User).where(User.partner_id == partner_id)
        .order_by(User.created_at.desc())
        .offset(offset).limit(limit)
    )
    users = users_result.scalars().all()

    referrals = []
    for u in users:
        # Get total commission from this user
        comm_result = await db.execute(
            select(func.coalesce(func.sum(PartnerCommission.commission_amount), 0)).where(
                PartnerCommission.partner_id == partner_id,
                PartnerCommission.user_id == u.id
            )
        )
        user_commission = comm_result.scalar() or 0

        referrals.append({
            "user_id": u.id,
            "email": u.email,
            "name": u.full_name or "Unknown",
            "signed_up": str(u.created_at) if u.created_at else None,
            "is_active": u.is_active,
            "is_paid": u.subscription_active,
            "total_commission": round(float(user_commission), 2),
        })

    return {
        "referrals": referrals,
        "pagination": {"page": page, "limit": limit, "total": total}
    }


@router.get("/{partner_id}/commissions")
async def get_partner_commissions(
    partner_id: int,
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Get commission history for a specific partner.
    """
    partner_result = await db.execute(select(Partner).where(Partner.id == partner_id))
    partner = partner_result.scalars().first()
    if not partner:
        raise HTTPException(status_code=404, detail="Partner not found")

    offset = (page - 1) * limit

    total_result = await db.execute(
        select(func.count(PartnerCommission.id)).where(
            PartnerCommission.partner_id == partner_id
        )
    )
    total = total_result.scalar() or 0

    comm_result = await db.execute(
        select(PartnerCommission).where(
            PartnerCommission.partner_id == partner_id
        ).order_by(PartnerCommission.created_at.desc())
        .offset(offset).limit(limit)
    )
    commissions = comm_result.scalars().all()

    items = []
    for c in commissions:
        user_result = await db.execute(select(User).where(User.id == c.user_id))
        user = user_result.scalars().first()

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
