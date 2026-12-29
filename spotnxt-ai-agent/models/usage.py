from sqlalchemy import Column, Integer, String, Float, ForeignKey, TIMESTAMP
from sqlalchemy.sql import func
from db.base import Base

class UsageLog(Base):
    """
    Business Intelligence Engine Table.
    Tracks every granular workflow execution, the model used, token usage,
    and the credit reservation/deduction lifecycle.
    """
    __tablename__ = "usage_logs"
    
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    
    workflow = Column(String, nullable=False, index=True) # e.g., 'campaign_generation', 'full_audit'
    model_used = Column(String, nullable=True) # e.g., 'gpt-5-mini', 'veo-3.1'
    
    tokens = Column(Integer, default=0)
    credits_charged = Column(Integer, default=0)
    reserved_credits = Column(Integer, default=0)
    
    # Lifecycle: PENDING -> COMPLETED or FAILED or REFUNDED
    status = Column(String, default="PENDING", index=True)
    
    execution_time_sec = Column(Float, nullable=True)
    error_message = Column(String, nullable=True)
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    completed_at = Column(TIMESTAMP(timezone=True), nullable=True)
