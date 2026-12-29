# api/routes/subscription.py
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from datetime import datetime, timedelta
import traceback

from db.session import get_db
from models.user import User
from models.subscription import SubscriptionPlan
from api.routes.auth import get_current_user # Make sure this import is correct
from schemas.subscription import (
    SubscriptionDetailsResponse, 
    CancelSubscriptionResponse, 
    AllPlansResponse
)
from sqlalchemy.future import select
from schemas.subscription import PlanDetails
from services.subscription.payment import payment_service # Import our service

router = APIRouter(
    prefix="/subscription",
    tags=["Subscription"],
)

@router.get("/plans", response_model=AllPlansResponse)
def get_all_subscription_plans(db: Session = Depends(get_db)):
    """
    NEW ENDPOINT
    Get all available subscription plans, structured for the
    Next.js pricing page with the monthly/annual toggle.
    """
    plans_data = payment_service.get_all_plans(db)
    # This returns: {"monthly_plans": [...], "annual_plans": [...]}
    return plans_data

@router.get("/me", response_model=SubscriptionDetailsResponse)
async def get_my_subscription(
    db: Session = Depends(get_db), 
    current_user: User = Depends(get_current_user)
):
    """
    Get the current authenticated user's subscription details.
    """
    if not current_user.subscription_active or not current_user.plan:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No active subscription found for this user."
        )

    try:
        subscription_data = {
            "planName": current_user.plan.name,
            "price": current_user.plan.price,
            "currency": current_user.plan.currency, # Added currency
            "renewsOn": current_user.subscription_expiry,
            "isActive": current_user.subscription_active
        }
        return subscription_data
    except Exception as e:
        print(f"Error preparing subscription data for user {current_user.id}: {traceback.format_exc()}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"An internal error occurred while preparing subscription data: {str(e)}"
        )

@router.post("/cancel", response_model=CancelSubscriptionResponse)
async def cancel_my_subscription(
    db: Session = Depends(get_db), 
    current_user: User = Depends(get_current_user)
):
    """
    Cancels a user's active subscription.
    """
    if not current_user.subscription_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You do not have an active subscription to cancel."
        )
        
    # Your logic for cancellation (e.g., call payment gateway API)
    # For now, just disabling it in the DB
    current_user.subscription_active = False
    db.commit()

    return {"status": "success", "message": "Your subscription has been cancelled and will not renew."}



@router.get("/plans/{plan_id}", response_model=PlanDetails)
async def get_single_plan_details(
    plan_id: int, 
    db: Session = Depends(get_db)
):
    """
    Get the details for a single subscription plan by its ID.
    """
    # Use select() from SQLAlchemy 2.0 style
    stmt = select(SubscriptionPlan).where(SubscriptionPlan.id == plan_id)
    result = db.execute(stmt)
    plan = result.scalar_one_or_none() # This is the modern way to get one or none

    if not plan:
        # This is the 404 your frontend is correctly handling
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="This plan could not be found."
        )
    
    return plan

@router.get("/top-ups")
def get_top_up_packs():
    """
    NEW ENDPOINT
    Returns the static configuration for Top-Up Credit Packs.
    """
    return {
        "status": "success",
        "top_ups": [
            {"id": "topup_100", "credits": 100, "price": 199.0, "currency": "INR", "name": "100 Credits Pack"},
            {"id": "topup_500", "credits": 500, "price": 799.0, "currency": "INR", "name": "500 Credits Pack"},
            {"id": "topup_2000", "credits": 2000, "price": 2999.0, "currency": "INR", "name": "2000 Credits Pack"}
        ]
    }