from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from typing import List, Optional
from db.session import get_async_db
from models.partner import Partner, PartnerStatus
from models.user import User
from models.admin import AdminUser
from services.auth import get_current_admin_user_async, create_access_token
from pydantic import BaseModel, EmailStr, ConfigDict

router = APIRouter(prefix="/admin/partners", tags=["Admin Partners"])

# --- Schemas ---
class PartnerCreate(BaseModel):
    name: str
    email: EmailStr
    partnerType: Optional[str] = None
    contactName: Optional[str] = None
    discountPercentage: Optional[str] = None
    commissionFee: Optional[str] = None

class PartnerUpdate(BaseModel):
    name: Optional[str] = None
    status: Optional[PartnerStatus] = None
    partnerType: Optional[str] = None

class PartnerResponse(BaseModel):
    id: int
    name: str
    email: str
    status: PartnerStatus
    joined_at: str
    signups: int = 0
    activated: int = 0
    paid: int = 0
    conversion: str = "0%"
    revenue: str = "₹0"
    referralCode: Optional[str] = None
    
    model_config = ConfigDict(from_attributes=True)

class PartnerSummary(BaseModel):
    totalPartners: int
    totalSignups: int
    totalRevenue: str
    avgConversionRate: str

class PartnersListResponse(BaseModel):
    partners: List[PartnerResponse]
    summary: PartnerSummary

class PayoutRecord(BaseModel):
    id: int
    partnerId: int
    partnerName: str
    amount: str
    status: str
    date: str

# --- Routes ---

@router.get("", response_model=PartnersListResponse)
async def list_partners(
    search: Optional[str] = None,
    status: Optional[str] = None,
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] List all partners with summary.
    """
    query = select(Partner)
    
    if search:
        query = query.where(Partner.name.ilike(f"%{search}%") | Partner.email.ilike(f"%{search}%"))
    
    result = await db.execute(query)
    partners = result.scalars().all()
    
    partner_list = [
        PartnerResponse(
            id=p.id,
            name=p.name,
            email=p.email,
            status=p.status,
            joined_at=str(p.joined_at),
            signups=45,  # Placeholder - would come from attribution tracking
            activated=32,
            paid=8,
            conversion="17.7%",
            revenue="₹1.2L",
            referralCode=f"{p.name.lower().replace(' ', '-')}-ref"
        ) for p in partners
    ]
    
    return PartnersListResponse(
        partners=partner_list,
        summary=PartnerSummary(
            totalPartners=len(partners),
            totalSignups=sum(p.signups for p in partner_list),
            totalRevenue="₹8.5L",
            avgConversionRate="18.2%"
        )
    )

@router.post("", response_model=PartnerResponse, status_code=status.HTTP_201_CREATED)
async def create_partner(
    payload: PartnerCreate,
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Create a new partner.
    """
    result = await db.execute(select(Partner).where(Partner.email == payload.email))
    existing = result.scalars().first()
    if existing:
        raise HTTPException(status_code=400, detail="Partner with this email already exists.")
        
    new_partner = Partner(
        name=payload.name,
        email=payload.email,
        status=PartnerStatus.PENDING
    )
    db.add(new_partner)
    await db.commit()
    await db.refresh(new_partner)
    
    return PartnerResponse(
        id=new_partner.id,
        name=new_partner.name,
        email=new_partner.email,
        status=new_partner.status,
        joined_at=str(new_partner.joined_at),
        referralCode=f"{new_partner.name.lower().replace(' ', '-')}-ref"
    )

@router.get("/payouts", response_model=List[PayoutRecord])
async def get_partner_payouts(
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Get payout history for all partners.
    """
    # Placeholder - would come from actual payout tracking system
    return [
        PayoutRecord(id=1, partnerId=1, partnerName="Venture Capital X", amount="₹42,000", status="Paid", date="2026-01-15"),
        PayoutRecord(id=2, partnerId=2, partnerName="Digital Agency Y", amount="₹28,500", status="Pending", date="2026-02-01"),
    ]

@router.get("/{partner_id}", response_model=PartnerResponse)
async def get_partner_details(
    partner_id: int,
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Get detailed info for a specific partner.
    """
    result = await db.execute(select(Partner).where(Partner.id == partner_id))
    partner = result.scalars().first()
    
    if not partner:
        raise HTTPException(status_code=404, detail="Partner not found")
        
    return PartnerResponse(
        id=partner.id,
        name=partner.name,
        email=partner.email,
        status=partner.status,
        joined_at=str(partner.joined_at),
        signups=45,
        activated=32,
        paid=8,
        conversion="17.7%",
        revenue="₹1.2L",
        referralCode=f"{partner.name.lower().replace(' ', '-')}-ref"
    )

@router.put("/{partner_id}", response_model=PartnerResponse)
async def update_partner(
    partner_id: int,
    payload: PartnerUpdate,
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Update partner details.
    """
    result = await db.execute(select(Partner).where(Partner.id == partner_id))
    partner = result.scalars().first()
    
    if not partner:
        raise HTTPException(status_code=404, detail="Partner not found")
    
    if payload.name:
        partner.name = payload.name
    if payload.status:
        partner.status = payload.status
    
    await db.commit()
    await db.refresh(partner)
    
    return PartnerResponse(
        id=partner.id,
        name=partner.name,
        email=partner.email,
        status=partner.status,
        joined_at=str(partner.joined_at),
        referralCode=f"{partner.name.lower().replace(' ', '-')}-ref"
    )

@router.post("/{partner_id}/demo-login")
async def partner_demo_login(
    partner_id: int,
    db: AsyncSession = Depends(get_async_db),
    # Optional: admin: AdminUser = Depends(get_current_admin_user_async) if you want only admins to trigger this,
    # or you can secure it with a Partner auth dependency if partners login themselves
):
    """
    Get a JWT for the Global Demo User associated with this Partner.
    The frontend can use this token to log the partner in as a Client for demo purposes.
    """
    result = await db.execute(select(Partner).where(Partner.id == partner_id))
    partner = result.scalars().first()
    
    if not partner:
        raise HTTPException(status_code=404, detail="Partner not found")
        
    if not partner.demo_user_id:
        raise HTTPException(
            status_code=400, 
            detail="This partner does not have a demo user mapped. Please assign demo_user_id."
        )
        
    # Generate a JWT for the linked Demo User
    demo_jwt = create_access_token(partner.demo_user_id)
    
    return {
        "status": "success",
        "demo_user_id": partner.demo_user_id,
        "access_token": demo_jwt,
        "token_type": "bearer",
        "message": "You can now use this token to access Spotnxt as the Demo User."
    }

