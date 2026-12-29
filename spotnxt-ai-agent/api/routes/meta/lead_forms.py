import logging
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, HttpUrl
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from db.session import get_async_db
from models.meta.ad_accounts import MetaAdAccount
from services.meta.meta_api import MetaAdsService
from services.auth import get_current_user

log = logging.getLogger("api.meta.lead_forms")
router = APIRouter()

# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

class CustomQuestionOptionSchema(BaseModel):
    value: str

class CustomQuestionSchema(BaseModel):
    type: str  # e.g. TEXT, SELECT
    question: str
    options: Optional[List[str]] = None

class LeadFormCreateRequest(BaseModel):
    name: str
    privacy_policy_url: str
    thank_you_url: str
    questions: List[str]
    form_type: str = "HIGHER_INTENT"
    intro_headline: str
    intro_description: Optional[str] = None
    custom_questions: Optional[List[CustomQuestionSchema]] = None
    # Assuming user_id or ad_account_id is needed to retrieve the token.
    # We will pass ad_account_id to fetch access token
    ad_account_id: str

# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@router.get("/pages/{page_id}/lead-forms", tags=["Meta Lead Forms"])
async def get_lead_forms(
    page_id: str,
    ad_account_id: str, # passed as query param to fetch the token
    db: AsyncSession = Depends(get_async_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Fetch existing lead generation forms for a Facebook Page.
    """
    result = await db.execute(
        select(MetaAdAccount).where(
            MetaAdAccount.fb_account_id == ad_account_id,
            MetaAdAccount.user_id == current_user.id,
        )
    )
    ad_account = result.scalar_one_or_none()
    if not ad_account:
        raise HTTPException(status_code=403, detail="Ad account not found or access denied.")

    try:
        meta = MetaAdsService()
        # Fetch the Page Access Token using the user access token
        page_details = await meta.get_entity_details(page_id, ad_account.access_token, fields="access_token")
        page_token = page_details.get("access_token")
        if not page_token:
            raise HTTPException(status_code=400, detail="Could not retrieve Page Access Token. Ensure the user has granted page permissions.")

        forms = await meta.get_page_lead_forms(page_id=page_id, access_token=page_token)
        return {"status": "success", "data": forms}
    except Exception as e:
        log.error(f"[LEAD_FORMS] Failed to fetch forms: {e}")
        raise HTTPException(status_code=502, detail=str(e))

@router.post("/pages/{page_id}/lead-forms", tags=["Meta Lead Forms"])
async def create_lead_form(
    page_id: str,
    request: LeadFormCreateRequest,
    db: AsyncSession = Depends(get_async_db),
    current_user: Any = Depends(get_current_user),
):
    """
    Create a new lead generation form for a Facebook Page.
    """
    result = await db.execute(
        select(MetaAdAccount).where(
            MetaAdAccount.fb_account_id == request.ad_account_id,
            MetaAdAccount.user_id == current_user.id,
        )
    )
    ad_account = result.scalar_one_or_none()
    if not ad_account:
        raise HTTPException(status_code=403, detail="Ad account not found or access denied.")

    # Transform payload for Meta API
    meta_questions = []
    
    # 1. Standard Fields
    for q_type in request.questions:
        meta_questions.append({
            "type": q_type,
            "key": q_type.lower()
        })
        
    # 2. Custom Questions
    if request.custom_questions:
        for idx, cq in enumerate(request.custom_questions):
            q_payload = {
                "type": "CUSTOM",
                "key": f"custom_question_{idx}",
                "label": cq.question
            }
            if cq.type.upper() == "SELECT" and cq.options:
                options_payload = []
                for opt_idx, opt_val in enumerate(cq.options):
                    options_payload.append({
                        "value": opt_val,
                        "key": f"option_{opt_idx}"
                    })
                q_payload["options"] = options_payload
            meta_questions.append(q_payload)

    # Construct the final Meta API payload
    meta_payload = {
        "name": request.name,
        "block_display_for_non_advertiser": True,
        "privacy_policy": {
            "url": str(request.privacy_policy_url)
        },
        "follow_up_action_url": str(request.thank_you_url),
        "form_type": request.form_type,
        "greeting": {
            "title": request.intro_headline,
            "body": [request.intro_description] if request.intro_description else [],
            "template": "CLASSIC"
        },
        "questions": meta_questions
    }

    try:
        meta = MetaAdsService()
        
        # Fetch the Page Access Token using the user access token
        page_details = await meta.get_entity_details(page_id, ad_account.access_token, fields="access_token")
        page_token = page_details.get("access_token")
        if not page_token:
            raise HTTPException(status_code=400, detail="Could not retrieve Page Access Token. Ensure the user has granted page permissions.")

        resp = await meta.create_page_lead_form(
            page_id=page_id,
            access_token=page_token,
            form_payload=meta_payload
        )
        return {
            "status": "success",
            "id": resp.get("id"),
            "name": request.name
        }
    except Exception as e:
        log.error(f"[LEAD_FORMS] Failed to create lead form: {e}")
        raise HTTPException(status_code=502, detail=str(e))
