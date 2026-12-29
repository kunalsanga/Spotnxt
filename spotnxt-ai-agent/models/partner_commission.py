# models/partner_commission.py
"""
Tracks every commission earned by a channel partner per user payment.
Created automatically when a referred user makes a successful payment.
"""
import enum
from sqlalchemy import Column, Integer, Float, String, DateTime, ForeignKey
from sqlalchemy import Enum as SQLAlchemyEnum
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from db.base import Base


class CommissionStatus(str, enum.Enum):
    PENDING = "pending"       # Just created, within hold period
    APPROVED = "approved"     # Hold period passed, ready for payout
    PAID = "paid"             # Included in a processed payout
    REJECTED = "rejected"     # Rejected by admin (e.g. chargeback)


class PartnerCommission(Base):
    __tablename__ = "partner_commissions"

    id = Column(Integer, primary_key=True, index=True)
    partner_id = Column(Integer, ForeignKey("partners.id"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    payment_id = Column(Integer, ForeignKey("payments.id"), nullable=False, unique=True)

    # --- Transaction Details ---
    payment_amount = Column(Float, nullable=False)        # Original payment amount
    commission_type = Column(String, nullable=False)       # "percentage" or "fixed" (snapshot)
    commission_rate = Column(Float, nullable=False)         # Rate at time of calculation
    commission_amount = Column(Float, nullable=False)       # Actual commission earned

    # --- Status ---
    status = Column(
        SQLAlchemyEnum(
            CommissionStatus,
            name="commissionstatus_enum",
            values_callable=lambda obj: [e.value for e in obj],
            create_type=False
        ),
        default=CommissionStatus.PENDING,
        nullable=False
    )

    note = Column(String, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    approved_at = Column(DateTime(timezone=True), nullable=True)

    # --- Relationships ---
    partner = relationship("Partner", back_populates="commissions")
    user = relationship("User")
    payment = relationship("Payment")
