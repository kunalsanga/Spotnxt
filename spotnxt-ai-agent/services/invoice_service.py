# services/invoice_service.py
"""
Invoice Service — generates invoice data from real Payment records.
Queries the payments table joined with subscription_plans, users, and coupons
to produce complete invoice data matching the SpotNxt Billing UI.
"""

import logging
from typing import Optional, List
from datetime import datetime

from sqlalchemy.orm import Session, joinedload
from sqlalchemy import desc
from fastapi import HTTPException, status

from models.payment import Payment, PaymentStatus
from models.user import User
from models.subscription import SubscriptionPlan
from models.coupon import Coupon

from schemas.invoice import (
    InvoiceResponse,
    InvoiceCompanyInfo,
    InvoiceBillTo,
    InvoiceLineItem,
    InvoiceTotals,
    InvoiceListItem,
    InvoiceListResponse,
)

logger = logging.getLogger(__name__)

# GST rate as configured in India
GST_RATE = 18.0


def _format_date(dt: Optional[datetime]) -> str:
    """Format a datetime to '24 June 2026' style."""
    if not dt:
        return "N/A"
    return dt.strftime("%-d %B %Y") if hasattr(dt, "strftime") else str(dt)


def _format_date_windows(dt: Optional[datetime]) -> str:
    """Windows-compatible date formatting (no %-d)."""
    if not dt:
        return "N/A"
    try:
        return dt.strftime("%d %B %Y").lstrip("0")
    except Exception:
        return str(dt)


def _generate_invoice_id(payment: Payment) -> str:
    """Generate a deterministic invoice ID from the payment record."""
    year = payment.created_at.year if payment.created_at else 2026
    return f"INV-{year}-{payment.id:03d}"


def _map_payment_status(status_val) -> str:
    """Map internal PaymentStatus enum to display string."""
    if status_val == PaymentStatus.SUCCESS:
        return "PAID"
    elif status_val == PaymentStatus.PENDING:
        return "PENDING"
    elif status_val == PaymentStatus.FAILED:
        return "FAILED"
    return "UNKNOWN"


def _build_line_items(plan: SubscriptionPlan, coupon: Optional[Coupon] = None) -> List[InvoiceLineItem]:
    """
    Build line items from the subscription plan.
    Includes the plan itself + any included features as separate items.
    """
    items = []

    # Main plan line item
    plan_detail = None
    if plan.credits_included and plan.credits_included > 0:
        plan_detail = f"{plan.credits_included} AI Credits Included"

    items.append(InvoiceLineItem(
        description=f"Spotnxt {plan.name}",
        detail=plan_detail,
        qty="1",
        amount=plan.price,
    ))

    # Feature line items from plan features (if available)
    if plan.features:
        for feature in plan.features:
            if isinstance(feature, str):
                items.append(InvoiceLineItem(
                    description=feature,
                    detail=None,
                    qty="Included",
                    amount=0,
                ))
            elif isinstance(feature, dict):
                items.append(InvoiceLineItem(
                    description=feature.get("name", feature.get("label", "Feature")),
                    detail=feature.get("detail"),
                    qty="Included",
                    amount=0,
                ))

    return items


def _calculate_totals(
    plan_price: float,
    discount: float = 0.0,
) -> InvoiceTotals:
    """Calculate subtotal, GST, and total."""
    subtotal = plan_price - discount
    gst_amount = round(subtotal * (GST_RATE / 100), 2)
    total = round(subtotal + gst_amount, 2)

    return InvoiceTotals(
        subtotal=round(subtotal, 2),
        gst_rate=GST_RATE,
        gst_amount=gst_amount,
        discount=round(discount, 2),
        total=total,
    )


class InvoiceService:
    """Service layer for invoice generation and retrieval."""

    # ─── Static company info (FROM section) ──────────────
    COMPANY_INFO = InvoiceCompanyInfo(
        name="Spotnxt",
        legal_name="YBOne Strategic Solutions Pvt Ltd",
        address="Chennai, Tamil Nadu",
        email="support@spotnxt.com",
        tagline="AI Agent for Performance Marketing",
    )

    def get_user_invoices(
        self,
        db: Session,
        user: User,
        page: int = 1,
        limit: int = 20,
    ) -> InvoiceListResponse:
        """
        Get paginated list of invoices for the authenticated user.
        Only returns successful (PAID) and pending payments.
        """
        # Count total
        total_query = db.query(Payment).filter(
            Payment.user_id == user.id,
            Payment.status.in_([PaymentStatus.SUCCESS, PaymentStatus.PENDING]),
        )
        total = total_query.count()

        # Fetch payments with eager-loaded plan
        payments = (
            db.query(Payment)
            .options(joinedload(Payment.plan))
            .filter(
                Payment.user_id == user.id,
                Payment.status.in_([PaymentStatus.SUCCESS, PaymentStatus.PENDING]),
            )
            .order_by(desc(Payment.created_at))
            .offset((page - 1) * limit)
            .limit(limit)
            .all()
        )

        invoices = []
        for p in payments:
            plan_name = p.plan.name if p.plan else "Unknown Plan"
            invoices.append(InvoiceListItem(
                invoice_id=_generate_invoice_id(p),
                date=_format_date_windows(p.created_at),
                plan_name=plan_name,
                amount=p.amount,
                currency=p.plan.currency if p.plan else "INR",
                currency_symbol="₹",
                status=_map_payment_status(p.status),
            ))

        return InvoiceListResponse(
            invoices=invoices,
            total=total,
            page=page,
            limit=limit,
        )

    def get_invoice_detail(
        self,
        db: Session,
        user: User,
        invoice_id: str,
    ) -> InvoiceResponse:
        """
        Get full invoice details for a specific payment.
        Parses the invoice_id (e.g. 'INV-2026-001') to extract the payment ID.
        """
        # Parse payment ID from invoice ID
        try:
            payment_id = int(invoice_id.split("-")[-1])
        except (ValueError, IndexError):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Invoice not found.",
            )

        # Fetch payment with all relationships
        payment = (
            db.query(Payment)
            .options(
                joinedload(Payment.plan),
                joinedload(Payment.user),
                joinedload(Payment.coupon),
            )
            .filter(
                Payment.id == payment_id,
                Payment.user_id == user.id,
            )
            .first()
        )

        if not payment:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Invoice not found.",
            )

        plan = payment.plan
        if not plan:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Invoice data is incomplete — plan not found.",
            )

        # Build all invoice sections
        bill_to = InvoiceBillTo(
            company_name=user.workspace_name or user.full_name or "Customer",
            email=user.email,
            gstin=None,  # GSTIN not stored in user model currently
        )

        line_items = _build_line_items(plan, payment.coupon)

        # Calculate totals
        discount = payment.amount_discounted or 0.0
        totals = _calculate_totals(
            plan_price=payment.original_amount,
            discount=discount,
        )

        # Coupon info
        coupon_code = None
        if payment.coupon:
            coupon_code = payment.coupon.code

        return InvoiceResponse(
            invoice_id=_generate_invoice_id(payment),
            status=_map_payment_status(payment.status),
            date=_format_date_windows(payment.created_at),
            due_date=_format_date_windows(payment.created_at),  # Due = same as paid date for now
            currency=plan.currency,
            currency_symbol="₹",
            from_company=self.COMPANY_INFO,
            bill_to=bill_to,
            line_items=line_items,
            totals=totals,
            payment_provider=payment.payment_provider,
            payment_transaction_id=payment.provider_transaction_id,
            payment_methods_accepted=["UPI", "Credit Card", "Debit Card", "Net Banking"],
            coupon_code=coupon_code,
        )

    def get_invoice_by_payment_id(
        self,
        db: Session,
        user: User,
        payment_id: int,
    ) -> InvoiceResponse:
        """
        Alternative lookup — get invoice by the internal payment ID directly.
        """
        payment = (
            db.query(Payment)
            .options(
                joinedload(Payment.plan),
                joinedload(Payment.user),
                joinedload(Payment.coupon),
            )
            .filter(
                Payment.id == payment_id,
                Payment.user_id == user.id,
            )
            .first()
        )

        if not payment:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Payment not found.",
            )

        invoice_id = _generate_invoice_id(payment)
        return self.get_invoice_detail(db, user, invoice_id)


# Singleton instance
invoice_service = InvoiceService()
