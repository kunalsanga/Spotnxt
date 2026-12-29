# models/logs/payment_log.py
from sqlalchemy import Column, Integer, ForeignKey, Text, TIMESTAMP
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship
from sqlalchemy.sql import text
from db.base import Base

class PaymentLog(Base):
    """
    Represents a log for a single payment transaction event.
    This table stores the raw request sent to the payment gateway and the
    raw response received from it.
    """
    __tablename__ = "payment_logs"

    id = Column(Integer, primary_key=True, index=True)
    
    # Foreign key to the main payment record.
    payment_id = Column(Integer, ForeignKey("payments.id"), nullable=False, index=True)
    
    # Describes the stage of the payment process (e.g., 'initiation_request', 'callback_response').
    log_type = Column(Text, nullable=False)
    
    # Stores the full JSON request sent to the payment provider.
    request_payload = Column(JSONB)
    
    # Stores the full raw response received from the payment provider.
    response_payload = Column(JSONB)
    
    # Timestamp for when the log entry was created.
    created_at = Column(TIMESTAMP(timezone=True), server_default=text("TIMEZONE('Asia/Kolkata', now())"))

    # Establishes the relationship back to the Payment model.
    payment = relationship("Payment", back_populates="logs")
