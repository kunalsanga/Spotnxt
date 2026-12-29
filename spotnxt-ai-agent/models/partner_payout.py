# models/partner_payout.py
"""
Tracks payout requests from channel partners and their processing status.
Partners request payouts; admins approve and process them.
"""
import enum
from sqlalchemy import Column, Integer, Float, String, DateTime, ForeignKey
from sqlalchemy import Enum as SQLAlchemyEnum
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from db.base import Base


class PayoutStatus(str, enum.Enum):
    REQUESTED = "requested"
    PROCESSING = "processing"
    COMPLETED = "completed"
    REJECTED = "rejected"


class PartnerPayout(Base):
    __tablename__ = "partner_payouts"

    id = Column(Integer, primary_key=True, index=True)
    partner_id = Column(Integer, ForeignKey("partners.id"), nullable=False, index=True)

    # --- Payout Details ---
    amount = Column(Float, nullable=False)
    status = Column(
        SQLAlchemyEnum(
            PayoutStatus,
            name="payoutstatus_enum",
            values_callable=lambda obj: [e.value for e in obj],
            create_type=False
        ),
        default=PayoutStatus.REQUESTED,
        nullable=False
    )
    payout_method = Column(String, nullable=True)   # "bank_transfer" or "upi"

    # --- Timestamps ---
    requested_at = Column(DateTime(timezone=True), server_default=func.now())
    processed_at = Column(DateTime(timezone=True), nullable=True)

    # --- Admin Processing ---
    processed_by = Column(Integer, ForeignKey("admin_users.id"), nullable=True)
    admin_notes = Column(String, nullable=True)
    transaction_ref = Column(String, nullable=True)  # External bank/UPI transaction reference

    # --- Relationships ---
    partner = relationship("Partner", back_populates="payouts")
