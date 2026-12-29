from sqlalchemy import Column, Integer, String, Text, ForeignKey, TIMESTAMP, Enum as SAEnum
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
import enum

from db.base import Base

class DocumentStatus(str, enum.Enum):
    PENDING = "PENDING"
    PARSED = "PARSED"
    ANALYZED = "ANALYZED"
    EXECUTED = "EXECUTED"
    FAILED = "FAILED"

class DocumentUpload(Base):
    """
    Persistence for document uploads used in campaign creation.
    Stores metadata, raw extracted text, and AI analysis.
    """
    __tablename__ = "document_uploads"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    
    # File details
    filename = Column(String(255), nullable=False)
    file_type = Column(String(50), nullable=False)  # pdf, docx, csv, etc.
    s3_url = Column(Text, nullable=True)  # URL to the raw file in S3
    
    # Processed content
    raw_text = Column(Text, nullable=True)  # Full extracted text
    intelligence_json = Column(JSONB, nullable=True)  # Structured analysis from LLM
    
    # Lifecycle
    status = Column(SAEnum(DocumentStatus), nullable=False, default=DocumentStatus.PENDING)
    error_message = Column(Text, nullable=True)
    
    # Timestamps
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    updated_at = Column(TIMESTAMP(timezone=True), onupdate=func.now())

    # Relationships
    user = relationship("User")
