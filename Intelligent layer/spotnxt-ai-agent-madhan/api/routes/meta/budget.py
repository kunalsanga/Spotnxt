# api/routes/meta/budget.py

import logging
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session, load_only

from db.session import get_db
from models.user import User
from models.meta.ad_accounts import MetaAdAccount
from services.meta.meta_api import MetaAdsService
from api.routes.auth import get_current_user
from schemas.meta.budget import (
    AccountBudgetResponse,
    CampaignBudgetResponse,
    BudgetAlertResponse,
    FullBudgetReportResponse,
)

router = APIRouter()
logger = logging.getLogger(__name__)


@router.get(
    "/meta/budget/{account_fb_id}",
    response_model=FullBudgetReportResponse,
    summary="Get Budget Report for an Ad Account",
    description=(
        "Returns the total budget remaining, amount spent, balance, and currency "
        "for the ad account, plus per-campaign budget and spend breakdowns. "
        "Includes alerts for empty budgets, payment failures, and disabled accounts."
    ),
)
async def get_budget_report(
    account_fb_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Fetch a comprehensive budget report for a Meta ad account.

    Returns:
    - **account**: Account-level budget info (spend_cap, amount_spent, balance, currency)
    - **active_campaigns**: Budget/spend for campaigns with status ACTIVE
    - **all_campaigns**: Budget/spend for ALL campaigns
    - **alerts**: Warnings/errors for empty budgets, payment issues, disabled accounts
    """
    # 1. Validate the ad account belongs to the current user
    ad_account = db.query(MetaAdAccount).options(
        load_only(
            MetaAdAccount.id,
            MetaAdAccount.fb_account_id,
            MetaAdAccount.user_id,
            MetaAdAccount.access_token,
        )
    ).filter(
        MetaAdAccount.fb_account_id == account_fb_id,
        MetaAdAccount.user_id == current_user.id,
    ).first()

    if not ad_account:
        raise HTTPException(
            status_code=404,
            detail="Ad account not found or you do not have permission to access it.",
        )

    if not ad_account.access_token:
        raise HTTPException(
            status_code=400,
            detail="No access token available for this ad account. Please reconnect your Meta account.",
        )

    # 2. Strip "act_" prefix if present (service methods add it internally)
    raw_id = account_fb_id.replace("act_", "")

    service = MetaAdsService()

    # 3. Fetch account budget info first (contains currency_offset)
    account_info = await service.get_account_budget_info(raw_id, ad_account.access_token)

    if not account_info:
        raise HTTPException(
            status_code=502,
            detail="Failed to fetch budget information from Meta. Please try again later.",
        )

    # 4. Fetch campaign budget info using the account's currency_offset
    currency_offset = account_info.get("currency_offset", 100)
    campaigns = await service.get_campaign_budget_info(
        raw_id, ad_account.access_token, currency_offset=currency_offset
    )

    # 4. Generate alerts
    alerts = service.get_account_alerts(account_info, campaigns)

    # 5. Separate active campaigns
    active_campaigns = [c for c in campaigns if c.get("status") == "ACTIVE"]

    # 6. Build response
    return FullBudgetReportResponse(
        account=AccountBudgetResponse(**account_info),
        active_campaigns=[CampaignBudgetResponse(**c) for c in active_campaigns],
        all_campaigns=[CampaignBudgetResponse(**c) for c in campaigns],
        alerts=[BudgetAlertResponse(**a) for a in alerts],
    )
