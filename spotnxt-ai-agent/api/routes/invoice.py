# api/routes/invoice.py
"""
User-facing Invoice API routes.
Provides authenticated users access to their payment invoices
with full details matching the SpotNxt Billing invoice design.
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from db.session import get_db
from models.user import User
from api.routes.auth import get_current_user
from services.invoice_service import invoice_service
from schemas.invoice import InvoiceResponse, InvoiceListResponse

router = APIRouter(
    prefix="/invoice",
    tags=["Invoice"],
)


@router.get("/list", response_model=InvoiceListResponse)
def list_my_invoices(
    page: int = Query(1, ge=1, description="Page number"),
    limit: int = Query(20, ge=1, le=100, description="Items per page"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Get a paginated list of invoices for the authenticated user.
    Only shows successful (PAID) and pending payments.
    
    Returns summary data suitable for an invoices list/table view.
    """
    return invoice_service.get_user_invoices(
        db=db,
        user=current_user,
        page=page,
        limit=limit,
    )


@router.get("/{invoice_id}", response_model=InvoiceResponse)
def get_invoice(
    invoice_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Get full invoice details by invoice ID (e.g. 'INV-2026-001').
    
    Returns complete invoice data including:
    - Company info (FROM / BILL TO)
    - Line items with descriptions, quantities, amounts
    - Subtotal, GST (18%), Total breakdown
    - Payment status, provider, and transaction ID
    - Accepted payment methods
    - Coupon/discount info (if applicable)
    """
    return invoice_service.get_invoice_detail(
        db=db,
        user=current_user,
        invoice_id=invoice_id,
    )


@router.get("/by-payment/{payment_id}", response_model=InvoiceResponse)
def get_invoice_by_payment(
    payment_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Get invoice by internal payment ID (useful after payment callback).
    
    This endpoint is convenient when redirecting from the payment success page
    where you have the payment_id but not the formatted invoice_id.
    """
    return invoice_service.get_invoice_by_payment_id(
        db=db,
        user=current_user,
        payment_id=payment_id,
    )
