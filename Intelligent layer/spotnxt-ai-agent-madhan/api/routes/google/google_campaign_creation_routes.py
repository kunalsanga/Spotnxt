# api/routes/google/google_campaign_creation_routes.py
"""
Google Campaign Creation API Routes

POST /api/google/campaign_creation/create-campaign
"""

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from db.session import get_async_db
from models.user import User
from models.google.google_ad_account import GoogleAdAccount
from api.routes.auth import get_current_user
from services.platforms.factory import get_platform_adapter

log = logging.getLogger("api.google_campaign_creation")
router = APIRouter(prefix="/google/campaign_creation", tags=["Google Campaign Creation"])

# ---------------------------------------------------------------------------
# Pydantic schemas — Multi-Variant Structure
# ---------------------------------------------------------------------------

class TargetingSchema(BaseModel):
    age_min:            int = Field(18, ge=18, le=65)
    age_max:            int = Field(65, ge=18, le=65)
    locations:          List[Dict[str, Any]] = Field(default_factory=list)
    interests:          List[Dict[str, Any]] = Field(default_factory=list)

class AdCopySchema(BaseModel):
    primary_text: str = Field(..., max_length=2000)
    headline:     str = Field(..., max_length=255)
    description:  str = Field("", max_length=255)

class CreativeSchema(BaseModel):
    image_hash:      str = ""
    call_to_action:  str = "LEARN_MORE"
    destination_url: str = ""

class AdSchema(BaseModel):
    ad_name:     str = "Ad Variation"
    ad_type:     str = "IMAGE"
    copy_angle:  Optional[str] = None
    ad_copy:     AdCopySchema
    creative:    CreativeSchema

class AdSetSchema(BaseModel):
    adset_name:           str = Field(..., min_length=1, max_length=400)
    strategy_label:       Optional[str] = None
    funnel_stage:         Optional[str] = None
    daily_budget:         Optional[int] = Field(None, ge=1)
    targeting:            TargetingSchema = Field(default_factory=TargetingSchema)
    ads:            List[AdSchema] = Field(default_factory=list)

class CreateCampaignRequest(BaseModel):
    user_id:            int
    ad_account_id:      str          
    campaign_name:      str = Field(..., min_length=1, max_length=400)
    objective:          str
    pixel_id:           Optional[str] = None
    total_overall_budget: Optional[float] = None
    duration_days:        Optional[int] = None
    ad_sets:            List[AdSetSchema] = Field(..., min_length=1)

# ---------------------------------------------------------------------------
# POST /create-campaign
# ---------------------------------------------------------------------------

@router.post("/create-campaign")
async def create_google_campaign(
    request: CreateCampaignRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_db),
):
    """
    Publish a multi-variant Google campaign using the Google Adapter Mutate API.
    """
    user_id = current_user.id

    # Validate ownership of the Google Ads Account
    result = await db.execute(
        select(GoogleAdAccount).where(
            GoogleAdAccount.google_customer_id == request.ad_account_id,
            GoogleAdAccount.user_id == user_id,
        )
    )
    ad_account = result.scalar_one_or_none()
    
    # If not found by google_customer_id, try checking by internal ID
    if not ad_account and request.ad_account_id.isdigit():
        ad_account = await db.get(GoogleAdAccount, int(request.ad_account_id))
        if not ad_account or ad_account.user_id != user_id:
            ad_account = None

    if not ad_account:
        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content={"status": "error", "message": f"Ad account '{request.ad_account_id}' not found or access denied."}
        )

    customer_id = ad_account.google_customer_id
    refresh_token = ad_account.oauth_refresh_token

    if not refresh_token:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"status": "error", "message": "Google Ads refresh token missing for this account."}
        )

    from services.platforms.google.auth import refresh_access_token
    try:
        access_token = refresh_access_token(refresh_token)
    except Exception as e:
        log.error(f"Failed to refresh access token: {e}")
        return JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={"status": "error", "message": "Failed to authenticate with Google Ads."}
        )

    adapter = get_platform_adapter("google")
    
    # If this account is managed by an MCC, set the login-customer-id header
    if getattr(ad_account, "manager_customer_id", None):
        adapter._api.login_customer_id = ad_account.manager_customer_id
    else:
        # Explicitly clear it so the global default from .env doesn't break direct account access
        adapter._api.login_customer_id = None
        
    created_campaign_id = None
    ad_sets_results = []
    
    # 1. Create the campaign
    campaign_params = {
        "name": request.campaign_name,
        "status": "PAUSED",
        "objective": request.objective.upper() if request.objective else "SEARCH"
    }
    
    campaign_response = await adapter.create_campaign(
        account_id=customer_id,
        access_token=access_token,
        params=campaign_params
    )
    
    if campaign_response.get("status") != "success":
        return JSONResponse(
            status_code=status.HTTP_502_BAD_GATEWAY,
            content={"status": "error", "stage": "campaign_creation", "message": campaign_response.get("message")}
        )
        
    mutate_result = campaign_response.get("result", {})
    resource_name = ""
    if mutate_result and "results" in mutate_result and len(mutate_result["results"]) > 0:
        resource_name = mutate_result["results"][0].get("resourceName", "")
        created_campaign_id = resource_name.split("/")[-1] if resource_name else None
        
    if not resource_name:
        return JSONResponse(
            status_code=status.HTTP_502_BAD_GATEWAY,
            content={"status": "error", "stage": "campaign_creation", "message": "Failed to retrieve created campaign resource."}
        )

    # 2. Iterate and create Ad Groups and Ads
    for ad_set in request.ad_sets:
        ad_group_params = {
            "campaign_resource_name": resource_name,
            "name": ad_set.adset_name,
            "status": "PAUSED",
            "type": "SEARCH_STANDARD"
        }
        
        ag_response = await adapter.create_ad_group(
            account_id=customer_id,
            access_token=access_token,
            params=ad_group_params
        )
        
        ag_resource_name = ""
        ag_mutate_result = ag_response.get("result", {})
        if ag_mutate_result and "results" in ag_mutate_result and len(ag_mutate_result["results"]) > 0:
            ag_resource_name = ag_mutate_result["results"][0].get("resourceName", "")
            
        ad_set_res = {
            "name": ad_set.adset_name,
            "success": bool(ag_resource_name),
            "ads": []
        }
            
        if ag_resource_name:
            # 3. Create Ads inside this Ad Group
            for ad in ad_set.ads:
                ad_params = {
                    "ad_group_resource_name": ag_resource_name,
                    "status": "PAUSED",
                    "headline": ad.ad_copy.headline,
                    "description": ad.ad_copy.primary_text or ad.ad_copy.description,
                    "link_url": ad.creative.destination_url or "https://example.com"
                }
                
                ad_response = await adapter.create_ad(
                    account_id=customer_id,
                    access_token=access_token,
                    params=ad_params
                )
                
                ad_set_res["ads"].append({
                    "name": ad.ad_name,
                    "success": ad_response.get("status") == "success"
                })
                
        ad_sets_results.append(ad_set_res)

    return JSONResponse(
        status_code=status.HTTP_201_CREATED,
        content={
            "status": "success",
            "campaign_id": created_campaign_id,
            "campaign_resource_name": resource_name,
            "ad_sets": ad_sets_results
        }
    )
