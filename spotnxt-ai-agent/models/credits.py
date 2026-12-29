# models/credit.py
import enum
from sqlalchemy import Column, Integer, String, ForeignKey, TIMESTAMP, Enum as SQLAlchemyEnum
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from db.base import Base

class CreditTransactionType(str, enum.Enum):
    """Enum for the different types of credit transactions."""
    SIGNUP = "SIGNUP"
    REFERRAL_BONUS = "REFERRAL_BONUS"
    PURCHASE_APPLIED = "PURCHASE_APPLIED"
    PROMOTION = "PROMOTION"
    ADMIN_GRANT = "ADMIN_GRANT"
    TASK_DEBIT = "TASK_DEBIT"
    TRIAL_BONUS = "TRIAL_BONUS"

class CreditTransaction(Base):
    """
    Represents a single transaction in the user credit ledger.
    """
    __tablename__ = "credit_transactions"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    
    amount = Column(Integer, nullable=False)
    
    # --- START OF FIX ---
    # The name='credittransactiontype' now exactly matches the manually created DB type.
    # create_type=False tells SQLAlchemy to use the existing type and not create a new one.
    transaction_type = Column(
        SQLAlchemyEnum(
            CreditTransactionType,
            name="credittransactiontype",
            create_type=False
        ),
        nullable=False
    )
    # --- END OF FIX ---
    
    description = Column(String, nullable=True)
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())

    user = relationship("User", back_populates="credit_transactions")
