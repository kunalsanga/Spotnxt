# api/routes/admin/coupons.py
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc, func
from typing import Optional, List
from datetime import datetime, timezone

from db.session import get_async_db
from services.auth import get_current_admin_user_async
from models.admin import AdminUser
from models.coupon import Coupon, CouponDiscountType, CouponScope
from models.coupon_usage import CouponUsage
from models.payment import Payment, PaymentStatus
from models.user import User
from schemas.admin.coupons import (
    CreateCouponRequest, UpdateCouponRequest, CouponResponse,
    CouponUsageDetailResponse, CouponDetailResponse,
    CouponAnalyticsSummary, CouponAnalyticsItem
)

router = APIRouter(prefix="/admin/coupons", tags=["Admin Coupons"])


# ──────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────

def _coupon_to_response(coupon: Coupon) -> CouponResponse:
    """Convert a Coupon ORM object into a CouponResponse schema."""
    now = datetime.now(timezone.utc)
    is_expired = (coupon.expiry_date.replace(tzinfo=timezone.utc) if coupon.expiry_date.tzinfo is None else coupon.expiry_date) < now
    return CouponResponse(
        id=coupon.id,
        code=coupon.code,
        discount_type=coupon.discount_type.value if hasattr(coupon.discount_type, "value") else str(coupon.discount_type),
        discount_value=coupon.discount_value,
        applicable_cycle=coupon.applicable_cycle.value if hasattr(coupon.applicable_cycle, "value") else str(coupon.applicable_cycle),
        expiry_date=coupon.expiry_date,
        is_active=coupon.is_active,
        usage_limit=coupon.usage_limit,
        times_used=coupon.times_used,
        remaining_uses=max(0, coupon.usage_limit - coupon.times_used),
        is_expired=is_expired,
        created_at=coupon.created_at,
        updated_at=coupon.updated_at,
    )


# ──────────────────────────────────────────────
# CRUD Routes
# ──────────────────────────────────────────────

@router.post("", response_model=CouponResponse)
async def create_coupon(
    payload: CreateCouponRequest,
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async),
):
    """
    [ADMIN] Create a new coupon with a manually chosen code.
    """
    # Check code uniqueness
    result = await db.execute(
        select(Coupon).where(func.upper(Coupon.code) == payload.code.strip().upper())
    )
    if result.scalars().first():
        raise HTTPException(status_code=400, detail="A coupon with this code already exists.")

    coupon = Coupon(
        code=payload.code.strip().upper(),
        discount_type=CouponDiscountType(payload.discount_type.value),
        discount_value=payload.discount_value,
        applicable_cycle=CouponScope(payload.applicable_cycle.value),
        expiry_date=payload.expiry_date,
        usage_limit=payload.usage_limit,
        is_active=True,
        times_used=0,
        created_by_admin_id=admin.id,
    )
    db.add(coupon)
    await db.commit()
    await db.refresh(coupon)

    return _coupon_to_response(coupon)


@router.get("", response_model=List[CouponResponse])
async def list_coupons(
    is_active: Optional[bool] = None,
    search: Optional[str] = None,
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async),
):
    """
    [ADMIN] List all coupons with optional filters.
    """
    query = select(Coupon).order_by(desc(Coupon.created_at))

    if is_active is not None:
        query = query.where(Coupon.is_active == is_active)
    if search:
        query = query.where(Coupon.code.ilike(f"%{search}%"))

    query = query.offset((page - 1) * limit).limit(limit)
    result = await db.execute(query)
    coupons = result.scalars().all()

    return [_coupon_to_response(c) for c in coupons]


@router.get("/analytics", response_model=CouponAnalyticsSummary)
async def get_coupon_analytics(
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async),
):
    """
    [ADMIN] Dashboard-level coupon analytics: totals + per-coupon performance.
    """
    now = datetime.now(timezone.utc)

    # --- Aggregate totals ---
    result = await db.execute(select(func.count(Coupon.id)))
    total_coupons = result.scalar() or 0

    result = await db.execute(
        select(func.count(Coupon.id)).where(Coupon.is_active == True, Coupon.expiry_date > now)
    )
    active_coupons = result.scalar() or 0

    result = await db.execute(
        select(func.count(Coupon.id)).where(Coupon.expiry_date <= now)
    )
    expired_coupons = result.scalar() or 0

    result = await db.execute(select(func.count(CouponUsage.id)))
    total_redemptions = result.scalar() or 0

    # Revenue & discount from successful coupon payments
    result = await db.execute(
        select(
            func.coalesce(func.sum(Payment.amount), 0),
            func.coalesce(func.sum(Payment.amount_discounted), 0),
        ).where(
            Payment.coupon_id.isnot(None),
            Payment.status == PaymentStatus.SUCCESS,
        )
    )
    row = result.one()
    total_revenue = float(row[0])
    total_discount = float(row[1])

    # --- Per-coupon breakdown ---
    all_coupons_result = await db.execute(select(Coupon).order_by(desc(Coupon.created_at)))
    all_coupons = all_coupons_result.scalars().all()

    coupon_items = []
    for c in all_coupons:
        # Get per-coupon revenue and discount
        result = await db.execute(
            select(
                func.coalesce(func.sum(Payment.amount), 0),
                func.coalesce(func.sum(Payment.amount_discounted), 0),
            ).where(
                Payment.coupon_id == c.id,
                Payment.status == PaymentStatus.SUCCESS,
            )
        )
        r = result.one()

        is_expired = (c.expiry_date.replace(tzinfo=timezone.utc) if c.expiry_date.tzinfo is None else c.expiry_date) < now

        coupon_items.append(CouponAnalyticsItem(
            id=c.id,
            code=c.code,
            discount_type=c.discount_type.value if hasattr(c.discount_type, "value") else str(c.discount_type),
            discount_value=c.discount_value,
            usage_limit=c.usage_limit,
            times_used=c.times_used,
            is_active=c.is_active,
            is_expired=is_expired,
            total_revenue=float(r[0]),
            total_discount_given=float(r[1]),
        ))

    return CouponAnalyticsSummary(
        total_coupons=total_coupons,
        active_coupons=active_coupons,
        expired_coupons=expired_coupons,
        total_redemptions=total_redemptions,
        total_revenue_with_coupons=round(total_revenue, 2),
        total_discount_given=round(total_discount, 2),
        coupons=coupon_items,
    )


@router.get("/{coupon_id}", response_model=CouponDetailResponse)
async def get_coupon_detail(
    coupon_id: int,
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async),
):
    """
    [ADMIN] Get a single coupon's details + who used it.
    """
    result = await db.execute(select(Coupon).where(Coupon.id == coupon_id))
    coupon = result.scalars().first()
    if not coupon:
        raise HTTPException(status_code=404, detail="Coupon not found.")

    # Fetch usages with user & payment info
    usage_result = await db.execute(
        select(CouponUsage).where(CouponUsage.coupon_id == coupon_id).order_by(desc(CouponUsage.used_at))
    )
    usages = usage_result.scalars().all()

    usage_details = []
    for u in usages:
        # Get user info
        user_result = await db.execute(select(User).where(User.id == u.user_id))
        user = user_result.scalars().first()

        # Get payment info
        pay_result = await db.execute(select(Payment).where(Payment.id == u.payment_id))
        pay = pay_result.scalars().first()

        usage_details.append(CouponUsageDetailResponse(
            user_id=u.user_id,
            user_email=user.email if user else "unknown",
            user_name=user.full_name if user else None,
            payment_id=u.payment_id,
            amount_discounted=pay.amount_discounted if pay else 0,
            final_amount_paid=pay.amount if pay else 0,
            used_at=u.used_at,
        ))

    return CouponDetailResponse(
        coupon=_coupon_to_response(coupon),
        usages=usage_details,
    )


@router.patch("/{coupon_id}", response_model=CouponResponse)
async def update_coupon(
    coupon_id: int,
    payload: UpdateCouponRequest,
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async),
):
    """
    [ADMIN] Update coupon fields (is_active, usage_limit, expiry_date, scope).
    """
    result = await db.execute(select(Coupon).where(Coupon.id == coupon_id))
    coupon = result.scalars().first()
    if not coupon:
        raise HTTPException(status_code=404, detail="Coupon not found.")

    if payload.is_active is not None:
        coupon.is_active = payload.is_active
    if payload.usage_limit is not None:
        if payload.usage_limit < coupon.times_used:
            raise HTTPException(status_code=400, detail="Usage limit cannot be less than current times_used.")
        coupon.usage_limit = payload.usage_limit
    if payload.expiry_date is not None:
        coupon.expiry_date = payload.expiry_date
    if payload.applicable_cycle is not None:
        coupon.applicable_cycle = CouponScope(payload.applicable_cycle.value)

    await db.commit()
    await db.refresh(coupon)

    return _coupon_to_response(coupon)


@router.delete("/{coupon_id}", response_model=CouponResponse)
async def delete_coupon(
    coupon_id: int,
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async),
):
    """
    [ADMIN] Soft-delete a coupon (sets is_active = False).
    """
    result = await db.execute(select(Coupon).where(Coupon.id == coupon_id))
    coupon = result.scalars().first()
    if not coupon:
        raise HTTPException(status_code=404, detail="Coupon not found.")

    coupon.is_active = False
    await db.commit()
    await db.refresh(coupon)

    return _coupon_to_response(coupon)
