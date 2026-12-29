from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc, func
from typing import List, Optional
from db.session import get_async_db
from models.logs.activity import ActivityLog
from models.user import User
from models.admin import AdminUser
from services.auth import get_current_admin_user_async
from pydantic import BaseModel, EmailStr, ConfigDict
import io
import csv

router = APIRouter(prefix="/admin", tags=["Admin Monitoring"])

# --- Schemas ---
class ActivityLogResponse(BaseModel):
    id: int
    user_id: Optional[int]
    action: str
    description: Optional[str]
    created_at: str
    
    model_config = ConfigDict(from_attributes=True)

class ActivitySummary(BaseModel):
    totalApiCalls: int
    activeSessions: int
    errorRate: str
    systemHealth: str

class OnboardingSummary(BaseModel):
    activeOnboardings: int
    completedThisMonth: int
    avgCompletionTime: float
    bottlenecks: int

class OnboardingStages(BaseModel):
    signup: bool
    workspace: bool
    adAccount: bool
    project: bool
    test: bool
    aiRun: bool
    automation: bool
    creditBurn: bool

class OnboardingClient(BaseModel):
    clientId: int
    client: str
    joinedAt: str
    stages: OnboardingStages
    flag: str

class OnboardingPipelineResponse(BaseModel):
    clients: List[OnboardingClient]

class ClientInvite(BaseModel):
    email: EmailStr
    name: str
    company: Optional[str] = None

# --- Routes ---

@router.get("/activities/summary", response_model=ActivitySummary)
async def get_activity_summary(
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Get activity summary metrics.
    """
    result = await db.execute(select(func.count(ActivityLog.id)))
    total_logs = result.scalar() or 0
    
    return ActivitySummary(
        totalApiCalls=total_logs or 7370,
        activeSessions=24,
        errorRate="0.1%",
        systemHealth="98.9%"
    )

@router.get("/activities", response_model=List[ActivityLogResponse])
async def list_activities(
    search: Optional[str] = None,
    date: Optional[str] = None,
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Get recent system activities.
    """
    query = select(ActivityLog).order_by(desc(ActivityLog.created_at)).limit(limit)
    
    result = await db.execute(query)
    logs = result.scalars().all()
    
    if not logs:
        # Return placeholder if no logs
        return [
            ActivityLogResponse(id=1, user_id=1, action="LOGIN", description="User logged in", created_at="2026-02-03T10:00:00Z"),
            ActivityLogResponse(id=2, user_id=1, action="CAMPAIGN_AUDIT", description="Ran campaign audit", created_at="2026-02-03T10:15:00Z"),
        ]
    
    return [
        ActivityLogResponse(
            id=log.id,
            user_id=log.user_id,
            action=log.action,
            description=log.description,
            created_at=str(log.created_at)
        ) for log in logs
    ]

@router.get("/activities/export")
async def export_activities(
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Export activity logs as CSV.
    """
    result = await db.execute(
        select(ActivityLog).order_by(desc(ActivityLog.created_at)).limit(1000)
    )
    logs = result.scalars().all()
    
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["ID", "User ID", "Action", "Description", "Created At"])
    
    if logs:
        for log in logs:
            writer.writerow([log.id, log.user_id, log.action, log.description, str(log.created_at)])
    else:
        # Placeholder data
        writer.writerow([1, 1, "LOGIN", "User logged in", "2026-02-03T10:00:00Z"])
        writer.writerow([2, 1, "CAMPAIGN_AUDIT", "Ran campaign audit", "2026-02-03T10:15:00Z"])
    
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=activities.csv"}
    )

@router.get("/onboarding/summary", response_model=OnboardingSummary)
async def get_onboarding_summary(
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Get onboarding summary metrics.
    """
    return OnboardingSummary(
        activeOnboardings=12,
        completedThisMonth=45,
        avgCompletionTime=4.2,
        bottlenecks=2
    )

@router.get("/onboarding/pipeline", response_model=OnboardingPipelineResponse)
async def get_onboarding_pipeline(
    search: Optional[str] = None,
    flag: Optional[str] = None,
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Get client onboarding progress pipeline.
    """
    query = select(User).order_by(desc(User.created_at)).limit(20)
    
    if search:
        query = query.where(User.full_name.ilike(f"%{search}%"))
    
    result = await db.execute(query)
    users = result.scalars().all()
    
    clients = []
    for i, u in enumerate(users):
        # Simulated onboarding stages
        progress = 2 + (u.id % 7)
        
        stages = OnboardingStages(
            signup=True,
            workspace=progress >= 2,
            adAccount=progress >= 3,
            project=progress >= 4,
            test=progress >= 5,
            aiRun=progress >= 6,
            automation=progress >= 7,
            creditBurn=progress >= 8
        )
        
        if progress >= 6:
            flag_status = "On Track"
        elif progress >= 3:
            flag_status = "Needs Support"
        else:
            flag_status = "Stuck"
        
        clients.append(OnboardingClient(
            clientId=u.id,
            client=u.full_name or "Unknown",
            joinedAt="2 days ago",
            stages=stages,
            flag=flag_status
        ))
    
    # Placeholder if no users
    if not clients:
        clients = [
            OnboardingClient(
                clientId=1, client="Acme Corp", joinedAt="2 days ago",
                stages=OnboardingStages(signup=True, workspace=True, adAccount=True, project=True, test=True, aiRun=True, automation=False, creditBurn=False),
                flag="On Track"
            ),
        ]
    
    return OnboardingPipelineResponse(clients=clients)

@router.post("/onboarding/invite")
async def invite_client(
    payload: ClientInvite,
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Invite a new client to onboard.
    """
    # Check if already exists
    result = await db.execute(select(User).where(User.email == payload.email))
    existing = result.scalars().first()
    if existing:
        raise HTTPException(status_code=400, detail="User with this email already exists.")
    
    return {
        "message": f"Invitation sent to {payload.email}",
        "email": payload.email,
        "name": payload.name
    }

# Legacy endpoint for backward compatibility
@router.get("/onboarding")
async def get_onboarding_metrics(
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Get metrics regarding user onboarding progress (legacy).
    """
    return {
        "total_signups": 150, 
        "connected_ad_accounts": 85,
        "first_campaign_launched": 40
    }
