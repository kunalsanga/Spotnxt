from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc
from sqlalchemy.exc import IntegrityError
from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, ConfigDict
from db.session import get_async_db
from models.admin import AdminUser
from services.auth import get_current_admin_user_async
from models.coupon import Coupon, CouponDiscountType, CouponScope

router = APIRouter(prefix="/admin/coupons", tags=["Admin Coupons"])

class CouponBase(BaseModel):
    code: str
    discount_type: CouponDiscountType
    discount_value: float
    applicable_cycle: CouponScope = CouponScope.ALL
    expiry_date: datetime
    is_active: bool = True
    usage_limit: int = 1

class CouponCreate(CouponBase):
    pass

class CouponUpdate(BaseModel):
    code: Optional[str] = None
    discount_type: Optional[CouponDiscountType] = None
    discount_value: Optional[float] = None
    applicable_cycle: Optional[CouponScope] = None
    expiry_date: Optional[datetime] = None
    is_active: Optional[bool] = None
    usage_limit: Optional[int] = None

class CouponResponse(CouponBase):
    id: int
    times_used: int
    created_at: datetime
    
    model_config = ConfigDict(from_attributes=True)

class CouponListResponse(BaseModel):
    coupons: List[CouponResponse]
    total: int
    page: int
    limit: int

@router.get("", response_model=CouponListResponse)
async def list_coupons(
    is_active: Optional[bool] = None,
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    query = select(Coupon).order_by(desc(Coupon.created_at))
    if is_active is not None:
        query = query.where(Coupon.is_active == is_active)
    
    # Get total count
    result = await db.execute(query)
    all_coupons = result.scalars().all()
    total = len(all_coupons)
    
    # Pagination
    paginated_query = query.offset((page - 1) * limit).limit(limit)
    paginated_result = await db.execute(paginated_query)
    coupons = paginated_result.scalars().all()
    
    return CouponListResponse(
        coupons=coupons,
        total=total,
        page=page,
        limit=limit
    )

@router.post("", response_model=CouponResponse, status_code=status.HTTP_201_CREATED)
async def create_coupon(
    coupon_in: CouponCreate,
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    new_coupon = Coupon(
        code=coupon_in.code.upper(),
        discount_type=coupon_in.discount_type,
        discount_value=coupon_in.discount_value,
        applicable_cycle=coupon_in.applicable_cycle,
        expiry_date=coupon_in.expiry_date,
        is_active=coupon_in.is_active,
        usage_limit=coupon_in.usage_limit
    )
    db.add(new_coupon)
    try:
        await db.commit()
        await db.refresh(new_coupon)
        return new_coupon
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=400, detail="Coupon with this code already exists.")

@router.get("/{coupon_id}", response_model=CouponResponse)
async def get_coupon(
    coupon_id: int,
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    result = await db.execute(select(Coupon).where(Coupon.id == coupon_id))
    coupon = result.scalars().first()
    if not coupon:
        raise HTTPException(status_code=404, detail="Coupon not found")
    return coupon

@router.patch("/{coupon_id}", response_model=CouponResponse)
async def update_coupon(
    coupon_id: int,
    coupon_in: CouponUpdate,
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    result = await db.execute(select(Coupon).where(Coupon.id == coupon_id))
    coupon = result.scalars().first()
    if not coupon:
        raise HTTPException(status_code=404, detail="Coupon not found")
    
    update_data = coupon_in.model_dump(exclude_unset=True)
    if 'code' in update_data:
        update_data['code'] = update_data['code'].upper()
        
    for key, value in update_data.items():
        setattr(coupon, key, value)
        
    try:
        await db.commit()
        await db.refresh(coupon)
        return coupon
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=400, detail="Coupon code already exists.")

@router.delete("/{coupon_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_coupon(
    coupon_id: int,
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    result = await db.execute(select(Coupon).where(Coupon.id == coupon_id))
    coupon = result.scalars().first()
    if not coupon:
        raise HTTPException(status_code=404, detail="Coupon not found")
    
    await db.delete(coupon)
    await db.commit()
    return None
