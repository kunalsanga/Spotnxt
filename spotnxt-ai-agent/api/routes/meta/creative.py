from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from db.session import get_db
from services.creative_analysis.creative_analysis_service import run_creative_analysis
from schemas.meta.creative_analysis import CreativeAnalysisRequest

router = APIRouter(prefix="/creative", tags=["Creative Analysis"])


@router.post("/analysis")
async def analyze_creatives(
    payload: CreativeAnalysisRequest,
    db: Session = Depends(get_db)
):
    return await run_creative_analysis(
        db=db,
        ad_account_id=int(payload.ad_account_id),
        campaign_ids=payload.config.campaign_ids
    )
