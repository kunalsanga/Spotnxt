# schemas/invoice.py
"""
Pydantic schemas for the Invoice API.
Maps to the SpotNxt Billing invoice design:
  - Company header (FROM / BILL TO)
  - Line items with qty & amount
  - Subtotal, GST (18%), Total
  - Payment status & method info
"""

from pydantic import BaseModel, Field
from typing import List, Optional
from datetime import datetime


# ────────────────────────────────────────────────────
# Shared / Nested Schemas
# ────────────────────────────────────────────────────

class InvoiceCompanyInfo(BaseModel):
    """FROM section — Spotnxt's company details (static)."""
    name: str = "Spotnxt"
    legal_name: str = "YBOne Strategic Solutions Pvt Ltd"
    address: str = "Chennai, Tamil Nadu"
    email: str = "support@spotnxt.com"
    tagline: str = "AI Agent for Performance Marketing"


class InvoiceBillTo(BaseModel):
    """BILL TO section — the customer's details."""
    company_name: Optional[str] = None
    email: str
    gstin: Optional[str] = None


class InvoiceLineItem(BaseModel):
    """A single line item on the invoice."""
    description: str
    detail: Optional[str] = None  # e.g., "400 AI Credits Included"
    qty: str                       # "1", "Included", etc.
    amount: float                  # ₹25,000 or ₹0


class InvoiceTotals(BaseModel):
    """Breakdown of subtotal, tax and total."""
    subtotal: float
    gst_rate: float = 18.0        # GST percentage
    gst_amount: float
    discount: float = 0.0
    total: float


# ────────────────────────────────────────────────────
# Full Invoice Response
# ────────────────────────────────────────────────────

class InvoiceResponse(BaseModel):
    """Complete invoice data matching the Spotnxt Billing UI."""
    invoice_id: str                 # INV-2026-001
    status: str                     # PAID, PENDING, FAILED
    date: str                       # "24 June 2026"
    due_date: str                   # "24 June 2026"
    currency: str = "INR"
    currency_symbol: str = "₹"

    # Company & Customer
    from_company: InvoiceCompanyInfo
    bill_to: InvoiceBillTo

    # Items
    line_items: List[InvoiceLineItem]

    # Totals
    totals: InvoiceTotals

    # Payment info
    payment_provider: Optional[str] = None
    payment_transaction_id: Optional[str] = None
    payment_methods_accepted: List[str] = [
        "UPI", "Credit Card", "Debit Card", "Net Banking"
    ]

    # Coupon / Discount
    coupon_code: Optional[str] = None

    class Config:
        from_attributes = True


# ────────────────────────────────────────────────────
# Invoice List (for listing user's invoices)
# ────────────────────────────────────────────────────

class InvoiceListItem(BaseModel):
    """Summary row for the invoices list page."""
    invoice_id: str
    date: str
    plan_name: str
    amount: float
    currency: str = "INR"
    currency_symbol: str = "₹"
    status: str


class InvoiceListResponse(BaseModel):
    """Paginated list of user invoices."""
    invoices: List[InvoiceListItem]
    total: int
    page: int
    limit: int
