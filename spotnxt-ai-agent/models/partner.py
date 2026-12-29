# models/partner.py
from sqlalchemy import Column, Integer, String, Float, Boolean, DateTime, ForeignKey
from sqlalchemy import Enum as SQLAlchemyEnum
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from db.base import Base
import enum


class PartnerStatus(str, enum.Enum):
    ACTIVE = "active"
    INACTIVE = "inactive"
    PENDING = "pending"


class PartnerType(str, enum.Enum):
    INDIVIDUAL = "individual"
    AGENCY = "agency"
    RESELLER = "reseller"
    AFFILIATE = "affiliate"


class CommissionType(str, enum.Enum):
    PERCENTAGE = "percentage"
    FIXED = "fixed"


class CommissionDuration(str, enum.Enum):
    ONE_TIME = "one_time"
    SIX_MONTHS = "6_months"
    TWELVE_MONTHS = "12_months"
    LIFETIME = "lifetime"


class Partner(Base):
    __tablename__ = "partners"

    id = Column(Integer, primary_key=True, index=True)

    # --- Identity ---
    name = Column(String, nullable=False)
    email = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=True)
    phone = Column(String, nullable=True)
    company_name = Column(String, nullable=True)

    # --- Partner Classification ---
    partner_type = Column(String, default="individual")

    # --- Referral Configuration ---
    referral_code = Column(String, unique=True, index=True, nullable=True)
    referral_link = Column(String, nullable=True)

    # --- Commission Configuration (set by Admin on creation) ---
    commission_type = Column(String, default="percentage")   # "percentage" or "fixed"
    commission_value = Column(Float, default=10.0)           # e.g. 10 = 10% or ₹10
    commission_duration = Column(String, default="lifetime")  # "one_time", "6_months", "12_months", "lifetime"

    # --- Financial Tracking ---
    total_earnings = Column(Float, default=0.0)
    pending_payout = Column(Float, default=0.0)
    paid_out = Column(Float, default=0.0)

    # --- Banking Details (for payouts) ---
    bank_account_name = Column(String, nullable=True)
    bank_account_number = Column(String, nullable=True)
    bank_ifsc = Column(String, nullable=True)
    upi_id = Column(String, nullable=True)

    # --- Status & Metadata ---
    status = Column(
        SQLAlchemyEnum(
            PartnerStatus,
            name="partnerstatus",
            values_callable=lambda obj: [e.value for e in obj],
            create_type=False
        ),
        default=PartnerStatus.PENDING
    )
    is_active = Column(Boolean, default=True)
    joined_at = Column(DateTime(timezone=True), server_default=func.now())
    last_login = Column(DateTime(timezone=True), nullable=True)

    # --- Relationships ---
    referred_users = relationship("User", back_populates="partner", foreign_keys="User.partner_id")
    commissions = relationship("PartnerCommission", back_populates="partner", cascade="all, delete-orphan")
    payouts = relationship("PartnerPayout", back_populates="partner", cascade="all, delete-orphan")
