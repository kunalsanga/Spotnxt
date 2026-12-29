from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from typing import List, Optional
from db.session import get_async_db
from models.meta.campaign import MetaCampaign
from models.admin import AdminUser
from services.auth import get_current_admin_user_async
from pydantic import BaseModel, ConfigDict

router = APIRouter(prefix="/admin/campaigns", tags=["Admin Campaigns"])

# --- Schemas ---
class CampaignCreate(BaseModel):
    name: str
    utmSource: Optional[str] = None
    utmMedium: Optional[str] = None
    utmCampaign: Optional[str] = None
    discountCode: Optional[str] = None
    discountRules: Optional[str] = None

class CampaignResponse(BaseModel):
    id: int
    name: str
    subName: Optional[str] = None
    status: str
    objective: str
    source: str = "DIRECT"
    medium: str = "ORGANIC"
    visits: int = 0
    signups: int = 0
    activationPercent: str = "0%"
    paidCustomers: int = 0
    revenue: str = "₹0"
    utmLink: Optional[str] = None
    daily_budget: Optional[int] = None
    lifetime_budget: Optional[int] = None
    
    model_config = ConfigDict(from_attributes=True)

class ActiveCampaign(BaseModel):
    name: str
    link: str
    slotsClaimed: int
    totalSlots: int
    revenue: str
    discountLogic: str

class CampaignsListResponse(BaseModel):
    campaigns: List[CampaignResponse]
    activeCampaign: Optional[ActiveCampaign] = None

# --- Routes ---

@router.get("", response_model=CampaignsListResponse)
async def list_campaigns(
    search: Optional[str] = None,
    source: Optional[str] = None,
    status: Optional[str] = None,
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] List all system campaigns.
    """
    query = select(MetaCampaign)
    
    if search:
        query = query.where(MetaCampaign.name.ilike(f"%{search}%"))
    if status:
        query = query.where(MetaCampaign.status == status)
    
    result = await db.execute(query)
    campaigns = result.scalars().all()
    
    campaign_list = []
    for c in campaigns:
        campaign_list.append(CampaignResponse(
            id=c.id,
            name=c.name,
            status=c.status,
            objective=c.objective,
            daily_budget=c.daily_budget,
            lifetime_budget=c.lifetime_budget,
            visits=1200,  # Placeholder
            signups=85,
            activationPercent="45%",
            paidCustomers=12,
            revenue="₹1.5L"
        ))
    
    return CampaignsListResponse(
        campaigns=campaign_list,
        activeCampaign=ActiveCampaign(
            name="First 100 Discount",
            link="https://spotnxt.com/signup?ref=first100",
            slotsClaimed=67,
            totalSlots=100,
            revenue="₹3.2L",
            discountLogic="First 100 signups get 20% off"
        ) if campaigns else None
    )

@router.post("", response_model=CampaignResponse, status_code=201)
async def create_campaign(
    payload: CampaignCreate,
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Create a new campaign/UTM link.
    """
    # For attribution campaigns, we create a tracking record
    # This is a simplified version - real implementation would track UTM params
    
    # Generate UTM link
    base_url = "https://spotnxt.com/signup"
    params = []
    if payload.utmSource:
        params.append(f"utm_source={payload.utmSource}")
    if payload.utmMedium:
        params.append(f"utm_medium={payload.utmMedium}")
    if payload.utmCampaign:
        params.append(f"utm_campaign={payload.utmCampaign}")
    
    utm_link = f"{base_url}?{'&'.join(params)}" if params else base_url
    
    return CampaignResponse(
        id=999,  # Placeholder
        name=payload.name,
        status="ACTIVE",
        objective="CONVERSIONS",
        utmLink=utm_link
    )

@router.get("/{campaign_id}", response_model=CampaignResponse)
async def get_campaign_details(
    campaign_id: int,
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Get detailed info for a specific campaign.
    """
    result = await db.execute(select(MetaCampaign).where(MetaCampaign.id == campaign_id))
    campaign = result.scalars().first()
    
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")
        
    return CampaignResponse(
        id=campaign.id,
        name=campaign.name,
        status=campaign.status,
        objective=campaign.objective,
        daily_budget=campaign.daily_budget,
        lifetime_budget=campaign.lifetime_budget
    )

