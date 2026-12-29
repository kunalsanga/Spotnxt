from sqlalchemy import Column, Integer, String, DateTime, func
from sqlalchemy.dialects.postgresql import JSONB
from db.base import Base

class ActivityLog(Base):
    """Audit log for admin actions."""
    __tablename__ = "activity_logs"
    
    id = Column(Integer, primary_key=True, index=True)
    actor_type = Column(String, nullable=False, default="user")  # "admin" or "user"
    actor_id = Column(Integer, nullable=True, index=True)  # ID of admin/user performing action
    action = Column(String, nullable=False, index=True)  # e.g., "login", "update_client"
    resource_type = Column(String, nullable=True)  # Entity affected e.g., "user", "partner"
    resource_id = Column(Integer, nullable=True)  # ID of affected entity
    details = Column(JSONB, nullable=True)  # Additional context/metadata
    created_at = Column(DateTime(timezone=True), server_default=func.now())
