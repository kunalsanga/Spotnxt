from sqlalchemy import Column, Integer, String, Text, ForeignKey, TIMESTAMP
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from sqlalchemy.dialects.postgresql import JSONB

from db.base import Base

class WhatsAppFlow(Base):
    __tablename__ = "whatsapp_flows"

    id = Column(Integer, primary_key=True, index=True)
    flow_id = Column(String(100), unique=True, nullable=False, index=True)
    name = Column(String(150), nullable=False)
    waba_id = Column(String(100), nullable=False, index=True)
    status = Column(String(50), default="draft")
    screens_json = Column(JSONB, nullable=False)
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    updated_at = Column(TIMESTAMP(timezone=True), onupdate=func.now())

    # Relationships
    templates = relationship("WhatsAppWelcomeTemplate", back_populates="flow")

class WhatsAppWelcomeTemplate(Base):
    __tablename__ = "whatsapp_welcome_templates"

    id = Column(Integer, primary_key=True, index=True)
    page_id = Column(String(100), nullable=False, index=True)
    template_name = Column(String(100), nullable=False)
    template_type = Column(String(50), nullable=False)  # 'start_conversations' OR 'collect_info'
    welcome_text = Column(Text, nullable=False)
    
    # Option 1 Specific fields
    prefilled_message = Column(String(255), nullable=True)
    faqs = Column(JSONB, nullable=True)  # Array of { question: "", automated_response: "" }
    
    # Option 2 Specific fields
    flow_id = Column(String(100), ForeignKey("whatsapp_flows.flow_id"), nullable=True)
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
    updated_at = Column(TIMESTAMP(timezone=True), onupdate=func.now())

    # Relationships
    flow = relationship("WhatsAppFlow", back_populates="templates")

class WhatsAppLead(Base):
    __tablename__ = "whatsapp_leads"

    id = Column(Integer, primary_key=True, index=True)
    lead_phone = Column(String(50), nullable=False, index=True)
    source_type = Column(String(50), nullable=False)  # 'text_or_faq' OR 'quick_reply' OR 'flow_form'
    captured_data = Column(JSONB, nullable=False)
    
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
