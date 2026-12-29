# routes/credits.py

from fastapi import APIRouter, Depends
from models.user import User
from api.routes.auth import get_current_user

router = APIRouter()

@router.get("/credits")
def get_credits(user: User = Depends(get_current_user)):
    """Simple endpoint specifically for the frontend to fetch the user's available credits."""
    return {"credits": user.credits}

@router.get("/me/credits")
def get_my_credits(current_user: User = Depends(get_current_user)):
    """Returns detailed credit and referral info."""
    return {
        "email": current_user.email,
        "credits": current_user.credits,
        "referral_code": current_user.referral_code,
        "referred_by": current_user.referred_by
    }
