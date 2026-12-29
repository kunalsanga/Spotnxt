import uuid
from sqlalchemy import Column, Integer, String, TIMESTAMP, Text, ForeignKey, JSON
from sqlalchemy.dialects.postgresql import UUID, ARRAY
from sqlalchemy.sql import text
from sqlalchemy.orm import relationship

from db.base import Base

class BrandProfile(Base):
    __tablename__ = "brand_profiles"

    # Use UUID for the ID as requested in the specification
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    
    # user_id should map to users.id which is an Integer
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    
    name = Column(String(100), nullable=False)
    description = Column(Text, nullable=True)
    logo_url = Column(String, nullable=True)
    
    primary_font = Column(String, default="Inter")
    secondary_font = Column(String, default="Inter")
    contact_info = Column(String(255), nullable=True)

    
    # Using JSON to store arrays to be dialect-agnostic, though ARRAY(String) works in Postgres
    colors = Column(JSON, nullable=False, default=list) 
    adjectives = Column(JSON, nullable=False, default=list)
    
    market_positioning = Column(Text, nullable=True)
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=text("TIMEZONE('Asia/Kolkata', now())"))
    updated_at = Column(TIMESTAMP(timezone=True), server_default=text("TIMEZONE('Asia/Kolkata', now())"), onupdate=text("TIMEZONE('Asia/Kolkata', now())"))

    # Relationship back to user
    user = relationship("User", backref="brand_profiles")
