# api/routes/payglocal.py
from fastapi import APIRouter, Depends, HTTPException, status, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session
import logging
from urllib.parse import quote

from db.session import get_db
from models.user import User
from api.routes.auth import get_current_user
from services.subscription.payment import payment_service
from schemas.payment import (
    PayGlocalInitiateRequest, PayGlocalInitiateResponse
)
from config import settings

router = APIRouter(
    prefix="/payglocal",
    tags=["PayGlocal International Payment"],
)
logger = logging.getLogger(__name__)


@router.post("/initiate", response_model=PayGlocalInitiateResponse)
def initiate_payglocal_payment(
    request: PayGlocalInitiateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Initiate an international payment via PayGlocal.
    Frontend should redirect the user to the returned redirect_url.
    """
    try:
        response_data = payment_service.initiate_payglocal_payment(
            db=db,
            current_user=current_user,
            plan_id=request.plan_id,
            coupon_code=request.coupon_code,
            country_code=request.country_code,
            currency_code=request.currency_code,
        )
        return response_data
    except HTTPException as e:
        raise e
    except Exception as e:
        logger.error(f"Failed to initiate PayGlocal payment for user {current_user.id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An unexpected error occurred while setting up your payment."
        )


@router.post("/webhook")
async def handle_payglocal_webhook(request: Request, db: Session = Depends(get_db)):
    """
    PayGlocal webhook endpoint.
    Receives a JSON body and an x-gl-token JWS header for verification.
    This endpoint is called by PayGlocal's server — NOT by the user's browser.
    """
    jws_token = request.headers.get("x-gl-token", "")
    
    try:
        raw_body = await request.body()
        import json
        body = json.loads(raw_body)
    except Exception as e:
        logger.error(f"PayGlocal webhook: Failed to parse JSON body. Error: {e}, Raw: {raw_body}")
        return {"status": "failure", "error": "Invalid JSON body"}

    logger.info(f"Received PayGlocal webhook: {body}")

    result = payment_service.handle_payglocal_webhook(db, body, jws_token)

    # Always return 200 to acknowledge receipt (PayGlocal expects this)
    return result


@router.get("/return")
async def handle_payglocal_return(request: Request, db: Session = Depends(get_db)):
    """
    User return URL after completing payment on PayGlocal's hosted page.
    Redirects user to the frontend success/failure page.
    """
    # PayGlocal appends query params like merchantTxnId, status, etc.
    merchant_txn_id = request.query_params.get("merchantTxnId", "")
    pg_status = request.query_params.get("status", "")

    logger.info(f"PayGlocal return: merchantTxnId={merchant_txn_id}, status={pg_status}")

    from models.payment import Payment, PaymentStatus
    payment = db.query(Payment).filter(
        Payment.provider_transaction_id == merchant_txn_id
    ).first()

    if payment and payment.status == PaymentStatus.SUCCESS:
        success_url = f"{settings.FRONTEND_URL}/pricing/payment-success?txn_id={merchant_txn_id}&gateway=payglocal"
        return RedirectResponse(url=success_url)
    elif payment and payment.status == PaymentStatus.FAILED:
        failure_url = f"{settings.FRONTEND_URL}/pricing/payment-failure?txn_id={merchant_txn_id}&gateway=payglocal&error={quote('Payment failed')}"
        return RedirectResponse(url=failure_url)
    else:
        # Payment might still be PENDING (webhook hasn't arrived yet).
        # Redirect to a "processing" state — frontend can poll for status.
        pending_url = f"{settings.FRONTEND_URL}/pricing/payment-success?txn_id={merchant_txn_id}&gateway=payglocal&status=processing"
        return RedirectResponse(url=pending_url)
