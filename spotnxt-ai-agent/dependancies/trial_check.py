from fastapi import Depends, HTTPException, status
from datetime import datetime
from models.user import User
from services.auth import get_current_user # or wherever your user fetcher is

def verify_trial_active(user: User = Depends(get_current_user)):
    """
    Blocks access if:
    1. User is NOT premium AND
    2. User is on Trial AND Trial has expired.
    
    
    # 1. Allow if they have an active paid subscription
    if user.is_premium:
        # Optional: Check subscription expiry if you have that logic
        return user

    # 2. Allow if they are in the trial period
    if user.is_trial:
        if user.trial_end and user.trial_end > datetime.utcnow():
            return user # Trial is valid
        else:
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail="Your 7-day free trial has expired. Please upgrade to continue."
            )

    # 3. If neither (e.g. trial expired and didn't pay), block.
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN, 
        detail="Active subscription required."
    )
    """
    return user

    