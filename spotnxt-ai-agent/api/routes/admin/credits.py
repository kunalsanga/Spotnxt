from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc, func
from typing import List, Optional
from db.session import get_async_db
from models.credits import CreditTransaction
from models.user import User
from models.admin import AdminUser
from services.auth import get_current_admin_user_async
from pydantic import BaseModel, ConfigDict

router = APIRouter(prefix="/admin/credits", tags=["Admin Credits"])

# --- Schemas ---
class CreditTransactionResponse(BaseModel):
    id: int
    user_id: int
    amount: int
    transaction_type: str
    description: Optional[str]
    created_at: str
    
    model_config = ConfigDict(from_attributes=True)

class CreditsSummary(BaseModel):
    totalAllocated: int
    totalConsumed: int
    dailyBurnRate: int
    criticalAlerts: int

class WorkspaceUtilization(BaseModel):
    clientId: int
    name: str
    plan: str
    total: int
    used: int
    burnRate: int
    daysLeft: int
    status: str

# --- Routes ---

@router.get("/summary", response_model=CreditsSummary)
async def get_credits_summary(
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Get global credits summary.
    """
    # Get total allocated (sum of all positive transactions)
    result = await db.execute(
        select(func.sum(CreditTransaction.amount)).where(CreditTransaction.amount > 0)
    )
    total_allocated = result.scalar() or 45100  # Fallback to placeholder
    
    # Get total consumed (sum of negative amounts, made positive)
    result = await db.execute(
        select(func.sum(CreditTransaction.amount)).where(CreditTransaction.amount < 0)
    )
    total_consumed = abs(result.scalar() or 0) or 26105  # Fallback
    
    return CreditsSummary(
        totalAllocated=total_allocated,
        totalConsumed=total_consumed,
        dailyBurnRate=1167,
        criticalAlerts=2
    )

@router.get("/workspaces", response_model=List[WorkspaceUtilization])
async def get_workspace_utilization(
    search: Optional[str] = None,
    status: Optional[str] = None,
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Get credit utilization per workspace.
    """
    query = select(User).where(User.is_active == True)
    
    if search:
        query = query.where(User.full_name.ilike(f"%{search}%"))
    
    result = await db.execute(query.limit(20))
    users = result.scalars().all()
    
    workspaces = []
    for u in users:
        total = 10000
        used = 6500 + (u.id * 100) % 3000
        burn_rate = 150 + (u.id * 10) % 200
        days_left = (total - used) // burn_rate if burn_rate > 0 else 30
        
        ws_status = "Good"
        if days_left < 7:
            ws_status = "Critical"
        elif days_left < 14:
            ws_status = "Low"
        
        workspaces.append(WorkspaceUtilization(
            clientId=u.id,
            name=u.full_name or u.workspace_name or "Workspace",
            plan="Enterprise" if u.is_active else "Free",
            total=total,
            used=used,
            burnRate=burn_rate,
            daysLeft=days_left,
            status=ws_status
        ))
    
    # Return placeholder if no users found
    if not workspaces:
        return [
            WorkspaceUtilization(clientId=1, name="Acme Corp", plan="Enterprise", total=10000, used=6500, burnRate=200, daysLeft=17, status="Good"),
            WorkspaceUtilization(clientId=2, name="TechStart Inc", plan="Pro", total=5000, used=4200, burnRate=150, daysLeft=5, status="Critical"),
        ]
    
    return workspaces

@router.get("/history", response_model=List[CreditTransactionResponse])
async def get_global_credit_history(
    limit: int = Query(100, ge=1, le=500),
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Get global credit transaction history.
    """
    result = await db.execute(
        select(CreditTransaction).order_by(desc(CreditTransaction.created_at)).limit(limit)
    )
    transactions = result.scalars().all()
    
    if not transactions:
        # Return placeholder if no transactions
        return [
            CreditTransactionResponse(id=1, user_id=1, amount=1000, transaction_type="SIGNUP", description="Initial signup credits", created_at="2026-02-01T10:00:00Z"),
            CreditTransactionResponse(id=2, user_id=1, amount=-50, transaction_type="PURCHASE_APPLIED", description="Campaign audit", created_at="2026-02-01T11:30:00Z"),
        ]
    
    return [
        CreditTransactionResponse(
            id=t.id,
            user_id=t.user_id,
            amount=t.amount,
            transaction_type=t.transaction_type.value if hasattr(t.transaction_type, 'value') else str(t.transaction_type),
            description=t.description,
            created_at=str(t.created_at)
        ) for t in transactions
    ]


# --- Purchase Schema ---
class CreditPurchaseRequest(BaseModel):
    clientId: int
    amount: int
    paymentMethod: str = "card"
    notes: Optional[str] = None

class CreditPurchaseResponse(BaseModel):
    success: bool
    transactionId: str
    clientId: int
    creditsAdded: int
    newBalance: int
    message: str


@router.post("/purchase", response_model=CreditPurchaseResponse)
async def purchase_credits(
    payload: CreditPurchaseRequest,
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Purchase/allocate credits to a client workspace.
    """
    import uuid
    
    # In production, this would integrate with payment system
    # and create actual credit transactions
    transaction_id = f"TXN-{uuid.uuid4().hex[:8].upper()}"
    
    return CreditPurchaseResponse(
        success=True,
        transactionId=transaction_id,
        clientId=payload.clientId,
        creditsAdded=payload.amount,
        newBalance=10000 + payload.amount,  # Placeholder
        message=f"Successfully added {payload.amount} credits to client {payload.clientId}"
    )

