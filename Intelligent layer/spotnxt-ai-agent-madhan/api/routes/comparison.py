from fastapi import APIRouter, Depends, HTTPException, Body
from typing import Dict, Any
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from schemas.meta.comparison import ComparisonRequest, ComparisonResponse
from services.meta.meta_api import MetaAdsService
from services.meta.comparison_service import ComparisonService
from services.meta.optimization_service import OptimizationService
from services.auth import get_current_user
from db.session import get_async_db
from models.user import User
from models.meta.ad_accounts import MetaAdAccount

router = APIRouter(prefix="/comparison", tags=["Comparison & Optimization"])

@router.post("/compare", response_model=ComparisonResponse)
async def compare_entities(
    request: ComparisonRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_db)
):
    """
    Compare two campaigns, ad sets, or ads to determine why one outperforms the other.
    Returns deterministic diffs and AI-generated insights/recommendations.
    """
    if len(request.entity_ids) != 2:
        raise HTTPException(status_code=400, detail="Exactly 2 entity_ids are required for comparison.")
        
    result = await db.execute(
        select(MetaAdAccount).where(
            MetaAdAccount.fb_account_id == request.ad_account_id,
            MetaAdAccount.user_id == current_user.id
        )
    )
    ad_account = result.scalar_one_or_none()
    
    if not ad_account or not ad_account.access_token:
        raise HTTPException(status_code=403, detail="Ad account not found or access token missing.")
        
    meta_api = MetaAdsService()
    comp_service = ComparisonService(meta_api)
    
    try:
        result = await comp_service.compare_entities(
            ad_account_id=request.ad_account_id,
            access_token=ad_account.access_token,
            level=request.level,
            entity_id_a=request.entity_ids[0],
            entity_id_b=request.entity_ids[1]
        )
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/apply")
async def apply_recommendation(
    action_payload: Dict[str, Any] = Body(...),
    ad_account_id: str = Body(..., embed=True),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_db)
):
    """
    Apply an AI-generated optimization recommendation to the Meta Ads account.
    """
    result = await db.execute(
        select(MetaAdAccount).where(
            MetaAdAccount.fb_account_id == ad_account_id,
            MetaAdAccount.user_id == current_user.id
        )
    )
    ad_account = result.scalar_one_or_none()
    
    if not ad_account or not ad_account.access_token:
        raise HTTPException(status_code=403, detail="Ad account not found or access token missing.")
        
    meta_api = MetaAdsService()
    opt_service = OptimizationService(meta_api)
    
    try:
        result = await opt_service.apply_recommendation(
            access_token=ad_account.access_token,
            action_payload=action_payload
        )
        return {"success": True, "meta_response": result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
