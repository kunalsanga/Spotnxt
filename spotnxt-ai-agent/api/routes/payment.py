# api/routes/payment.py
from fastapi import APIRouter, Depends, HTTPException, status, Request
from fastapi.responses import RedirectResponse  # <-- 1. IMPORT RedirectResponse
from sqlalchemy.orm import Session
import logging
from urllib.parse import quote  # <-- 2. IMPORT quote for URL encoding

from db.session import get_db
from models.user import User
from api.routes.auth import get_current_user
from services.subscription.payment import payment_service
from schemas.payment import (
    ValidateCouponRequest, ValidateCouponResponse,
    InitiatePaymentRequest, InitiatePaymentResponse
)
from config import settings  # <-- 3. IMPORT settings for FRONTEND_URL

router = APIRouter(
    prefix="/payment",
    tags=["Payment"],
)
logger = logging.getLogger(__name__)

@router.post("/validate-coupon", response_model=ValidateCouponResponse)
def check_coupon_validity(
    request: ValidateCouponRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Frontend endpoint to check a coupon's validity and get
    the discounted price *before* starting payment.
    """
    return payment_service.get_validated_coupon_data(
        db, 
        plan_id=request.plan_id, 
        coupon_code=request.coupon_code,
        user_id=current_user.id
    )

@router.post("/initiate", response_model=InitiatePaymentResponse)
def initiate_payment(
    request: InitiatePaymentRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Securely initiate a payment. This re-validates the coupon
    and final price on the server before generating a payment token.
    """
    try:
        response_data = payment_service.initiate_payment_request(
            db=db,
            current_user=current_user,
            plan_id=request.plan_id,
            coupon_code=request.coupon_code
        )
        return response_data
    except HTTPException as e:
        raise e
    except Exception as e:
        logger.error(f"Failed to initiate payment for user {current_user.id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred while setting up your payment."
        )

@router.post("/callback")
async def handle_worldline_callback(request: Request, db: Session = Depends(get_db)):
    """
    The Worldline callback endpoint.
    It expects data in a form-url-encoded format (msg=...).
    """
    form_data = await request.form()
    response_msg = form_data.get("msg")
    
    if not response_msg:
        logger.error("Callback received with no 'msg' field.")
        # We can't redirect without a txn_id, so this is a hard error
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid callback data.")
        
    logger.info(f"Received payment callback: {response_msg}")
    
    result = payment_service.handle_payment_callback(db, response_msg)
    
    # --- THIS IS THE FIX (as per your frontend dev's request) ---
    
    if result["status"] == "success":
        # Redirect to the success page
        success_url = f"{settings.FRONTEND_URL}/pricing/payment-success?txn_id={result['txn_id']}"
        return RedirectResponse(url=success_url)
    
    elif result["status"] == "already_processed":
        # It's a success, just redirect them
        success_url = f"{settings.FRONTEND_URL}/pricing/payment-success?txn_id={result['txn_id']}&status=processed"
        return RedirectResponse(url=success_url)

    else:
        # Status is "failure"
        error_message = result.get('error', 'Payment failed')
        error_encoded = quote(error_message) # URL-encode the error message
        
        failure_url = f"{settings.FRONTEND_URL}/pricing/payment-failure?error={error_encoded}&txn_id={result.get('txn_id', 'N/A')}"
        return RedirectResponse(url=failure_url)
    # --- END OF FIX ---