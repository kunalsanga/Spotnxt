from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from typing import List, Optional
from db.session import get_async_db
from services.auth import get_current_admin_user_async 
from models.admin import AdminUser
from models.user import User
from pydantic import BaseModel, EmailStr, ConfigDict

router = APIRouter(prefix="/admin/clients", tags=["Admin Clients"])

# --- Schemas ---
class ClientCreate(BaseModel):
    email: EmailStr
    full_name: str
    workspace_name: Optional[str] = None

class ClientUpdate(BaseModel):
    full_name: Optional[str] = None
    workspace_name: Optional[str] = None
    is_active: Optional[bool] = None

class ClientResponse(BaseModel):
    id: int
    name: str
    email: str
    company: Optional[str] = None
    plan: str = "Free"
    status: str = "Active"
    workspace_name: Optional[str] = None
    is_active: bool
    creditsUsed: int = 0
    creditsTotal: int = 1000
    lastActive: str = "Recently"
    testsToday: int = 0
    manager: Optional[str] = None
    created_at: str
    
    model_config = ConfigDict(from_attributes=True)

class ClientSummary(BaseModel):
    totalClients: int
    activeClients: int
    atRiskClients: int
    platformLoad: int

class ClientsListResponse(BaseModel):
    clients: List[ClientResponse]
    summary: ClientSummary

# --- Routes ---

@router.get("", response_model=ClientsListResponse)
async def list_clients(
    skip: int = 0, 
    limit: int = Query(100, ge=1, le=200),
    search: Optional[str] = None,
    status: Optional[str] = None,
    plan: Optional[str] = None,
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] List all clients (Users) with summary.
    """
    query = select(User)
    
    if search:
        query = query.where(User.email.ilike(f"%{search}%") | User.full_name.ilike(f"%{search}%"))
        
    query = query.offset(skip).limit(limit)
    
    result = await db.execute(query)
    users = result.scalars().all()
    
    # Get total count
    count_result = await db.execute(select(func.count(User.id)))
    total_count = count_result.scalar() or 0
    
    client_list = []
    for u in users:
        client_status = "Active" if u.is_active else "Inactive"
        if u.is_active:  # Simple at-risk logic placeholder
            import random
            if random.random() < 0.1:
                client_status = "At Risk"
        
        client_list.append(ClientResponse(
            id=u.id,
            name=u.full_name or "Unknown",
            email=u.email,
            company=u.workspace_name,
            plan="Enterprise" if u.is_active else "Free",
            status=client_status,
            workspace_name=u.workspace_name,
            is_active=u.is_active,
            creditsUsed=500,  # Placeholder
            creditsTotal=1000,
            lastActive="2 min ago",
            testsToday=5,
            created_at=str(u.created_at)
        ))
    
    active_count = len([c for c in client_list if c.status == "Active"])
    at_risk_count = len([c for c in client_list if c.status == "At Risk"])
    
    return ClientsListResponse(
        clients=client_list,
        summary=ClientSummary(
            totalClients=total_count,
            activeClients=active_count,
            atRiskClients=at_risk_count,
            platformLoad=75
        )
    )

@router.post("", response_model=ClientResponse, status_code=status.HTTP_201_CREATED)
async def create_client(
    payload: ClientCreate,
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Add a new client.
    """
    # Check existing
    result = await db.execute(select(User).where(User.email == payload.email))
    existing = result.scalars().first()
    if existing:
        raise HTTPException(status_code=400, detail="Client with this email already exists.")
    
    new_user = User(
        email=payload.email,
        full_name=payload.full_name,
        workspace_name=payload.workspace_name,
        hashed_password="placeholder",  # Would be set via invite flow
        is_active=True
    )
    db.add(new_user)
    await db.commit()
    await db.refresh(new_user)
    
    return ClientResponse(
        id=new_user.id,
        name=new_user.full_name or "Unknown",
        email=new_user.email,
        workspace_name=new_user.workspace_name,
        is_active=new_user.is_active,
        created_at=str(new_user.created_at)
    )

@router.get("/{client_id}", response_model=ClientResponse)
async def get_client_details(
    client_id: int,
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Get detailed info for a specific client.
    """
    result = await db.execute(select(User).where(User.id == client_id))
    user = result.scalars().first()
    
    if not user:
        raise HTTPException(status_code=404, detail="Client not found")
        
    return ClientResponse(
        id=user.id,
        name=user.full_name or "Unknown",
        email=user.email,
        workspace_name=user.workspace_name,
        is_active=user.is_active,
        created_at=str(user.created_at)
    )

@router.put("/{client_id}", response_model=ClientResponse)
async def update_client(
    client_id: int,
    payload: ClientUpdate,
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Update client details.
    """
    result = await db.execute(select(User).where(User.id == client_id))
    user = result.scalars().first()
    
    if not user:
        raise HTTPException(status_code=404, detail="Client not found")
    
    if payload.full_name is not None:
        user.full_name = payload.full_name
    if payload.workspace_name is not None:
        user.workspace_name = payload.workspace_name
    if payload.is_active is not None:
        user.is_active = payload.is_active
    
    await db.commit()
    await db.refresh(user)
    
    return ClientResponse(
        id=user.id,
        name=user.full_name or "Unknown",
        email=user.email,
        workspace_name=user.workspace_name,
        is_active=user.is_active,
        created_at=str(user.created_at)
    )

@router.delete("/{client_id}", status_code=status.HTTP_200_OK)
async def delete_client(
    client_id: int,
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Delete a client completely and handle all foreign key constraints.
    """
    result = await db.execute(select(User).where(User.id == client_id))
    user = result.scalars().first()
    
    if not user:
        raise HTTPException(status_code=404, detail="Client not found")

    try:
        # Manually clear out related records if they don't have ON DELETE CASCADE set up at the DB level
        
        # 1. Meta Integrations
        from models.meta.ad_accounts import MetaOAuthAccount, MetaAdAccount
        await db.execute(MetaAdAccount.__table__.delete().where(MetaAdAccount.user_id == client_id))
        await db.execute(MetaOAuthAccount.__table__.delete().where(MetaOAuthAccount.user_id == client_id))
        
        # 2. Google Integrations
        from models.google.google_ads import GoogleAdAccount
        await db.execute(GoogleAdAccount.__table__.delete().where(GoogleAdAccount.user_id == client_id))
        
        # 3. Credits
        from models.credit_log import CreditLog
        await db.execute(CreditLog.__table__.delete().where(CreditLog.user_id == client_id))
        
        # 4. Payments
        from models.payment import Payment
        await db.execute(Payment.__table__.delete().where(Payment.user_id == client_id))
        
        # 5. Agent Tasks
        from models.agent_task import AgentTask
        await db.execute(AgentTask.__table__.delete().where(AgentTask.user_id == client_id))

        # 6. Delete the User
        await db.delete(user)
        await db.commit()
        
        return {"message": "User and all associated data deleted successfully."}
        
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to delete user due to foreign key conflict: {str(e)}")

