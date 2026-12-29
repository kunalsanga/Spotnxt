from sqlalchemy import Column, Integer, String, Enum as SQLAlchemyEnum, DateTime, func, ForeignKey
from sqlalchemy.orm import relationship
from db.base import Base
import enum

class PartnerStatus(str, enum.Enum):
    ACTIVE = "active"
    INACTIVE = "inactive"
    PENDING = "pending"

class Partner(Base):
    __tablename__ = "partners"
    
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    email = Column(String, unique=True, index=True, nullable=False)
    # Use `values_callable` to explicitly tell SQLAlchemy to use the `.value` (lowercase)
    status = Column(
        SQLAlchemyEnum(
            PartnerStatus,
            name="partnerstatus",
            values_callable=lambda obj: [e.value for e in obj],
            create_type=False  # We've already created this type in the DB
        ),
        default=PartnerStatus.PENDING
    )
    joined_at = Column(DateTime(timezone=True), server_default=func.now())
    demo_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    # Optional relationship if needed
    demo_user = relationship("User", foreign_keys=[demo_user_id])
