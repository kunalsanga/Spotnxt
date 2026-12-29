from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc, func
from sqlalchemy.orm import selectinload
from typing import List, Optional
from db.session import get_async_db
from services.auth import get_current_admin_user_async 
from models.admin import AdminUser
from models.user import User
from models.payment import Payment, PaymentStatus
from models.subscription import SubscriptionPlan
from models.coupon import Coupon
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
    email: str
    date: str
    planName: str
    amount: str
    currency: str
    status: str
    paymentProvider: Optional[str] = None
    couponCode: Optional[str] = None

class InvoicesListResponse(BaseModel):
    invoices: List[Invoice]
    pagination: dict

class InvoiceLineItem(BaseModel):
    description: str
    detail: Optional[str] = None
    qty: str
    amount: float

class InvoiceTotals(BaseModel):
    subtotal: float
    gst_rate: float
    gst_amount: float
    discount: float
    total: float

class InvoiceBillTo(BaseModel):
    company_name: Optional[str] = None
    email: str
    gstin: Optional[str] = None

class InvoiceDetail(BaseModel):
    invoiceId: str
    clientId: int
    client: str
    email: str
    date: str
    dueDate: str
    currency: str
    currencySymbol: str
    status: str
    fromCompany: dict
    billTo: InvoiceBillTo
    lineItems: List[InvoiceLineItem]
    totals: InvoiceTotals
    paymentProvider: Optional[str] = None
    paymentTransactionId: Optional[str] = None
    couponCode: Optional[str] = None
    paymentMethodsAccepted: List[str]

# --- Constants ---
GST_RATE = 18.0
COMPANY_INFO = {
    "name": "Spotnxt",
    "legal_name": "YBOne Strategic Solutions Pvt Ltd",
    "address": "Chennai, Tamil Nadu",
    "email": "support@spotnxt.com",
    "tagline": "AI Agent for Performance Marketing",
}

# --- Helper Functions ---
def _format_date(dt):
    if not dt:
        return "N/A"
    try:
        return dt.strftime("%d %B %Y").lstrip("0")
    except Exception:
        return str(dt)

def _map_status(status_val) -> str:
    if status_val == PaymentStatus.SUCCESS:
        return "PAID"
    elif status_val == PaymentStatus.PENDING:
        return "PENDING"
    elif status_val == PaymentStatus.FAILED:
        return "FAILED"
    return "UNKNOWN"

def _generate_invoice_id(payment: Payment) -> str:
    year = payment.created_at.year if payment.created_at else 2026
    return f"INV-{year}-{payment.id:03d}"


# --- Routes ---

@router.get("/summary", response_model=BillingSummary)
async def get_billing_summary(
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Get billing summary with live revenue metrics from payments table.
    """
    from datetime import datetime, timedelta
    from sqlalchemy import and_
    
    today = datetime.utcnow().date()
    month_start = today.replace(day=1)
    
    # Today's revenue (successful payments)
    today_result = await db.execute(
        select(func.coalesce(func.sum(Payment.amount), 0)).where(
            and_(
                Payment.status == PaymentStatus.SUCCESS,
                func.date(Payment.created_at) == today
            )
        )
    )
    today_revenue = today_result.scalar() or 0
    
    # Monthly revenue
    monthly_result = await db.execute(
        select(func.coalesce(func.sum(Payment.amount), 0)).where(
            and_(
                Payment.status == PaymentStatus.SUCCESS,
                func.date(Payment.created_at) >= month_start
            )
        )
    )
    monthly_mrr = monthly_result.scalar() or 0
    
    # Pending payments
    pending_result = await db.execute(
        select(
            func.count(Payment.id),
            func.coalesce(func.sum(Payment.amount), 0)
        ).where(Payment.status == PaymentStatus.PENDING)
    )
    pending_row = pending_result.first()
    pending_count = pending_row[0] if pending_row else 0
    pending_amount = pending_row[1] if pending_row else 0
    
    # Failed payments
    failed_result = await db.execute(
        select(func.count(Payment.id)).where(Payment.status == PaymentStatus.FAILED)
    )
    failed_count = failed_result.scalar() or 0
    
    return BillingSummary(
        todayRevenue=f"₹{today_revenue:,.2f}",
        monthlyMRR=f"₹{monthly_mrr:,.2f}",
        pendingPayments=PendingPayments(count=pending_count, amount=f"₹{pending_amount:,.2f}"),
        failedPayments=FailedPayments(count=failed_count, retryAttempts=0)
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
    [ADMIN] Get billing history / invoices list from real payment data.
    """
    # Build query with eager loading
    query = (
        select(Payment)
        .options(
            selectinload(Payment.user),
            selectinload(Payment.plan),
            selectinload(Payment.coupon),
        )
        .order_by(desc(Payment.created_at))
    )
    
    # Filter by status
    if status:
        status_map = {
            "paid": PaymentStatus.SUCCESS,
            "pending": PaymentStatus.PENDING,
            "failed": PaymentStatus.FAILED,
        }
        mapped = status_map.get(status.lower())
        if mapped:
            query = query.where(Payment.status == mapped)
    
    # Search by user name or email (requires join)
    if search:
        query = query.join(Payment.user).where(
            User.full_name.ilike(f"%{search}%") | User.email.ilike(f"%{search}%")
        )
    
    # Count total
    count_query = select(func.count()).select_from(query.subquery())
    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0
    
    # Paginate
    query = query.offset((page - 1) * limit).limit(limit)
    result = await db.execute(query)
    payments = result.scalars().unique().all()
    
    invoices = []
    for p in payments:
        user = p.user
        plan = p.plan
        coupon = p.coupon
        
        invoices.append(Invoice(
            invoiceId=_generate_invoice_id(p),
            clientId=user.id if user else 0,
            client=user.full_name or user.workspace_name or "Unknown" if user else "Unknown",
            email=user.email if user else "N/A",
            date=_format_date(p.created_at),
            planName=plan.name if plan else "Unknown Plan",
            amount=f"₹{p.amount:,.2f}",
            currency=plan.currency if plan else "INR",
            status=_map_status(p.status),
            paymentProvider=p.payment_provider,
            couponCode=coupon.code if coupon else None,
        ))
    
    return InvoicesListResponse(
        invoices=invoices,
        pagination={"page": page, "limit": limit, "total": total}
    )

@router.get("/invoices/{invoice_id}", response_model=InvoiceDetail)
async def get_invoice_details(
    invoice_id: str,
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Get detailed info for a specific invoice with full breakdown.
    """
    # Parse payment ID from invoice ID (e.g. 'INV-2026-001' -> 1)
    try:
        payment_id = int(invoice_id.split("-")[-1])
    except (ValueError, IndexError):
        raise HTTPException(status_code=404, detail="Invoice not found")
    
    result = await db.execute(
        select(Payment)
        .options(
            selectinload(Payment.user),
            selectinload(Payment.plan),
            selectinload(Payment.coupon),
        )
        .where(Payment.id == payment_id)
    )
    payment = result.scalars().first()
    
    if not payment:
        raise HTTPException(status_code=404, detail="Invoice not found")
    
    user = payment.user
    plan = payment.plan
    coupon = payment.coupon
    
    if not plan:
        raise HTTPException(status_code=500, detail="Invoice data incomplete — plan not found")
    
    # Build line items
    line_items = []
    plan_detail = None
    if plan.credits_included and plan.credits_included > 0:
        plan_detail = f"{plan.credits_included} AI Credits Included"
    
    line_items.append(InvoiceLineItem(
        description=f"Spotnxt {plan.name}",
        detail=plan_detail,
        qty="1",
        amount=plan.price,
    ))
    
    # Add plan features as line items
    if plan.features:
        for feature in plan.features:
            if isinstance(feature, str):
                line_items.append(InvoiceLineItem(
                    description=feature, detail=None, qty="Included", amount=0
                ))
            elif isinstance(feature, dict):
                line_items.append(InvoiceLineItem(
                    description=feature.get("name", "Feature"),
                    detail=feature.get("detail"),
                    qty="Included",
                    amount=0,
                ))
    
    # Calculate totals
    discount = payment.amount_discounted or 0.0
    subtotal = payment.original_amount - discount
    gst_amount = round(subtotal * (GST_RATE / 100), 2)
    total = round(subtotal + gst_amount, 2)
    
    totals = InvoiceTotals(
        subtotal=round(subtotal, 2),
        gst_rate=GST_RATE,
        gst_amount=gst_amount,
        discount=round(discount, 2),
        total=total,
    )
    
    bill_to = InvoiceBillTo(
        company_name=user.workspace_name or user.full_name or "Customer" if user else "Customer",
        email=user.email if user else "N/A",
        gstin=None,
    )
    
    return InvoiceDetail(
        invoiceId=invoice_id,
        clientId=user.id if user else 0,
        client=user.full_name or "Unknown" if user else "Unknown",
        email=user.email if user else "N/A",
        date=_format_date(payment.created_at),
        dueDate=_format_date(payment.created_at),
        currency=plan.currency,
        currencySymbol="₹",
        status=_map_status(payment.status),
        fromCompany=COMPANY_INFO,
        billTo=bill_to,
        lineItems=line_items,
        totals=totals,
        paymentProvider=payment.payment_provider,
        paymentTransactionId=payment.provider_transaction_id,
        couponCode=coupon.code if coupon else None,
        paymentMethodsAccepted=["UPI", "Credit Card", "Debit Card", "Net Banking"],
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
    [ADMIN] Export billing reports as CSV from real payment data.
    """
    query = (
        select(Payment)
        .options(
            selectinload(Payment.user),
            selectinload(Payment.plan),
            selectinload(Payment.coupon),
        )
        .order_by(desc(Payment.created_at))
        .limit(500)
    )
    
    result = await db.execute(query)
    payments = result.scalars().unique().all()
    
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "Invoice ID", "Client", "Email", "Date", "Plan",
        "Original Amount", "Discount", "Final Amount",
        "Currency", "Status", "Payment Provider", "Transaction ID", "Coupon"
    ])
    
    for p in payments:
        user = p.user
        plan = p.plan
        coupon = p.coupon
        
        writer.writerow([
            _generate_invoice_id(p),
            user.full_name or "Unknown" if user else "Unknown",
            user.email if user else "N/A",
            _format_date(p.created_at),
            plan.name if plan else "Unknown",
            f"₹{p.original_amount:,.2f}",
            f"₹{p.amount_discounted:,.2f}" if p.amount_discounted else "₹0.00",
            f"₹{p.amount:,.2f}",
            plan.currency if plan else "INR",
            _map_status(p.status),
            p.payment_provider or "N/A",
            p.provider_transaction_id or "N/A",
            coupon.code if coupon else "None",
        ])
    
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=billing_report.csv"}
    )
