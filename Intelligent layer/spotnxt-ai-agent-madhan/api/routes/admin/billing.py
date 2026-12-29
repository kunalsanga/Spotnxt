from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc
from typing import List, Optional
from db.session import get_async_db
from services.auth import get_current_admin_user_async 
from models.admin import AdminUser
from models.user import User
from pydantic import BaseModel
import io
import csv

router = APIRouter(prefix="/admin/billing", tags=["Admin Billing"])

# --- Schemas ---
class PendingPayments(BaseModel):
    count: int
    amount: str

class FailedPayments(BaseModel):
    count: int
    retryAttempts: int

class BillingSummary(BaseModel):
    todayRevenue: str
    monthlyMRR: str
    pendingPayments: PendingPayments
    failedPayments: FailedPayments

class Invoice(BaseModel):
    invoiceId: str
    clientId: int
    client: str
    date: str
    amount: str
    status: str
    ltv: str
    mrr: str

class InvoicesListResponse(BaseModel):
    invoices: List[Invoice]
    pagination: dict

class InvoiceDetail(BaseModel):
    invoiceId: str
    clientId: int
    client: str
    email: str
    date: str
    amount: str
    status: str
    items: List[dict]
    paymentMethod: str
    ltv: str
    mrr: str

# --- Routes ---

@router.get("/summary", response_model=BillingSummary)
async def get_billing_summary(
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Get billing summary with revenue metrics.
    """
    return BillingSummary(
        todayRevenue="$4,280",
        monthlyMRR="$28,400",
        pendingPayments=PendingPayments(count=3, amount="$1,297"),
        failedPayments=FailedPayments(count=1, retryAttempts=2)
    )

@router.get("/invoices", response_model=InvoicesListResponse)
async def get_invoices(
    search: Optional[str] = None,
    status: Optional[str] = None,
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Get billing history / invoices list.
    """
    # Get users to simulate invoice data
    query = select(User).order_by(desc(User.created_at)).offset((page-1)*limit).limit(limit)
    
    if search:
        query = query.where(User.full_name.ilike(f"%{search}%") | User.email.ilike(f"%{search}%"))
    
    result = await db.execute(query)
    users = result.scalars().all()
    
    invoices = []
    for i, u in enumerate(users):
        inv_status = ["Paid", "Paid", "Pending", "Failed"][i % 4]
        invoices.append(Invoice(
            invoiceId=f"INV-2026-{1000 + u.id}",
            clientId=u.id,
            client=u.full_name or u.workspace_name or "Unknown",
            date="Feb 01, 2026",
            amount=f"${500 + (u.id * 50) % 1000:.2f}",
            status=inv_status,
            ltv=f"${5000 + u.id * 200:.2f}",
            mrr=f"${500 + (u.id * 50) % 500:.2f}"
        ))
    
    return InvoicesListResponse(
        invoices=invoices,
        pagination={"page": page, "limit": limit, "total": len(invoices)}
    )

@router.get("/invoices/{invoice_id}", response_model=InvoiceDetail)
async def get_invoice_details(
    invoice_id: str,
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Get detailed info for a specific invoice.
    """
    # Parse invoice ID to get client ID
    try:
        client_id = int(invoice_id.split("-")[-1]) - 1000
    except:
        raise HTTPException(status_code=404, detail="Invoice not found")
    
    result = await db.execute(select(User).where(User.id == client_id))
    user = result.scalars().first()
    
    if not user:
        raise HTTPException(status_code=404, detail="Invoice not found")
    
    return InvoiceDetail(
        invoiceId=invoice_id,
        clientId=user.id,
        client=user.full_name or "Unknown",
        email=user.email,
        date="Feb 01, 2026",
        amount="$999.00",
        status="Paid",
        items=[
            {"description": "Enterprise Plan - Monthly", "amount": "$999.00"},
        ],
        paymentMethod="Credit Card ending in 4242",
        ltv="$15,840",
        mrr="$999"
    )

@router.post("/invoices/{invoice_id}/retry")
async def retry_failed_payment(
    invoice_id: str,
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Retry a failed payment.
    """
    # In real implementation, would trigger payment retry through Stripe/Razorpay
    return {
        "message": f"Payment retry initiated for invoice {invoice_id}",
        "invoiceId": invoice_id,
        "status": "RETRY_PENDING"
    }

@router.get("/export")
async def export_billing_reports(
    startDate: Optional[str] = None,
    endDate: Optional[str] = None,
    format: str = Query("csv", enum=["csv", "excel"]),
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Export billing reports as CSV.
    """
    result = await db.execute(select(User).order_by(desc(User.created_at)).limit(100))
    users = result.scalars().all()
    
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Invoice ID", "Client", "Email", "Date", "Amount", "Status", "LTV", "MRR"])
    
    for u in users:
        writer.writerow([
            f"INV-2026-{1000 + u.id}",
            u.full_name or "Unknown",
            u.email,
            "Feb 01, 2026",
            f"${500 + (u.id * 50) % 1000:.2f}",
            "Paid",
            f"${5000 + u.id * 200:.2f}",
            f"${500 + (u.id * 50) % 500:.2f}"
        ])
    
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=billing_report.csv"}
    )

