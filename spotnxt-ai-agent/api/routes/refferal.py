# api/routes/referral.py
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

# Import your dependencies and services
from db.session import get_db
from models.user import User
# Corrected the import path
from services.subscription.credit import credit_service
# Assuming you have a dependency to get the current authenticated user
from api.routes.user import get_current_user 

# --- START OF CHANGE ---
# Added the prefix to the router as per the PRD
router = APIRouter(
    prefix="",
    tags=["Referrals"],
)

# The path is now just "/me" as the prefix handles the rest
@router.get("/referrals/me")
# --- END OF CHANGE ---
def get_my_referral_stats(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Provides all necessary data for the authenticated user's
    "Refer & Earn" page.
    """
    stats = credit_service.get_referral_stats(db, current_user)
    return stats
