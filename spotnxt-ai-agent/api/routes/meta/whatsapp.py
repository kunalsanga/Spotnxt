import logging
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
import json

from db.session import get_db
from models.user import User
from models.meta.ad_accounts import MetaAdAccount, MetaOAuthAccount
from models.meta.whatsapp import WhatsAppFlow, WhatsAppWelcomeTemplate
from api.routes.auth import get_current_user
from services.meta.whatsapp_api import WhatsAppService

router = APIRouter()
logger = logging.getLogger(__name__)

# --- Pydantic Schemas ---
class FAQItem(BaseModel):
    question: str
    automated_response: Optional[str] = None

class WhatsAppWelcomeTemplateCreate(BaseModel):
    page_id: str
    template_name: str
    template_type: str = Field(..., description="'start_conversations' OR 'collect_info'")
    welcome_text: str
    
    # Option 1 fields
    prefilled_message: Optional[str] = None
    faqs: Optional[List[FAQItem]] = None
    
    # Option 2 fields
    flow_id: Optional[str] = None
    flow_json: Optional[str] = None  # Passed from frontend if they want backend to create flow

class FlowCreateRequest(BaseModel):
    waba_id: str
    name: str
    flow_json: str

# --- API Endpoints ---

@router.post(
    "/meta/whatsapp/templates",
    summary="Save WhatsApp Chat Builder Template",
    tags=["WhatsApp Automation"]
)
async def save_whatsapp_template(
    payload: WhatsAppWelcomeTemplateCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Save the WhatsApp Chat Builder configuration for an ad campaign.
    If 'faqs' is provided, it processes Ice Breakers.
    """
    faqs_dict = [faq.model_dump() for faq in payload.faqs] if payload.faqs else None
    
    template = WhatsAppWelcomeTemplate(
        page_id=payload.page_id,
        template_name=payload.template_name,
        template_type=payload.template_type,
        welcome_text=payload.welcome_text,
        prefilled_message=payload.prefilled_message,
        faqs=faqs_dict,
        flow_id=payload.flow_id
    )
    db.add(template)
    db.commit()
    db.refresh(template)
    return {"status": "success", "template_id": template.id}

@router.get(
    "/meta/whatsapp/templates",
    summary="Get WhatsApp Chat Builder Templates",
    tags=["WhatsApp Automation"]
)
async def get_whatsapp_templates(
    page_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Fetch all WhatsApp templates saved for a specific Facebook Page ID.
    Used to populate the dropdown in the Campaign Generator UI.
    """
    templates = db.query(WhatsAppWelcomeTemplate).filter(
        WhatsAppWelcomeTemplate.page_id == page_id
    ).all()
    
    return {
        "status": "success",
        "templates": [
            {
                "id": t.id,
                "template_name": t.template_name,
                "template_type": t.template_type,
                "welcome_text": t.welcome_text,
                "faqs": t.faqs
            }
            for t in templates
        ]
    }


@router.post(
    "/meta/whatsapp/flows",
    summary="Create & Publish WhatsApp Flow",
    tags=["WhatsApp Automation"]
)
async def create_whatsapp_flow(
    payload: FlowCreateRequest,
    meta_access_token: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Creates a Flow container, uploads the JSON layout, and publishes it.
    """
    if not meta_access_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Meta access token is required."
        )

    wa_service = WhatsAppService()
    try:
        # 1. Create Container
        flow_id = await wa_service.create_flow(payload.waba_id, meta_access_token, payload.name)
        
        # 2. Upload JSON Asset
        await wa_service.upload_flow_assets(flow_id, meta_access_token, payload.flow_json)
        
        # 3. Publish
        await wa_service.publish_flow(flow_id, meta_access_token)
        
        # Save to DB
        new_flow = WhatsAppFlow(
            flow_id=flow_id,
            name=payload.name,
            waba_id=payload.waba_id,
            status="PUBLISHED",
            screens_json=json.loads(payload.flow_json)
        )
        db.add(new_flow)
        db.commit()
        db.refresh(new_flow)
        
        return {"status": "success", "flow_id": flow_id}
        
    except Exception as e:
        logger.error(f"[WHATSAPP FLOW] Failed to create flow: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create WhatsApp Flow: {str(e)}"
        )
