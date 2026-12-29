# api/routes/user.py

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

# Database and model imports
from db.session import get_db
from models.user import User
from models.meta.ad_accounts import MetaAdAccount 
from schemas.user import UserResponse, UserSetDefaultAccount 

# Centralized Authentication Dependency
from api.routes.auth import get_current_user


router = APIRouter()


@router.get("/me", response_model=UserResponse, tags=["User"])
async def get_user_profile(current_user: User = Depends(get_current_user)):
    """
    Retrieves the complete profile for the currently authenticated user.
    """
    return current_user



@router.put("/me/user-preference", response_model=UserResponse, tags=["User Preference"])
async def set_default_ad_account( 
    account_data: UserSetDefaultAccount,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Sets the default (last selected) ad account for the user.
    """
    
    # --- Validation Logic ---
    account_to_set = db.query(MetaAdAccount).filter(
        MetaAdAccount.user_id == current_user.id,
        MetaAdAccount.fb_account_id == account_data.account_id
    ).first()

    if not account_to_set:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ad account not found or does not belong to this user."
        )
            
    # --- Save Preference ---
    current_user.default_ad_account_id = account_data.account_id
    
    db.add(current_user)
    db.commit()
    db.refresh(current_user)
    
    return current_user

# --- END: RENAMED ENDPOINT ---