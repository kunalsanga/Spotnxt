# services/subscription/payment.py
import uuid
import json
import time
from typing import Dict, Tuple, Optional
from datetime import datetime, timedelta, timezone  # <-- FIX 1: IMPORT TIMEZONE
from sqlalchemy.orm import Session
from sqlalchemy import func
from fastapi import HTTPException, status
import logging

from config import settings
from models.user import User
from models.payment import Payment, PaymentStatus
from models.subscription import SubscriptionPlan, BillingCycle
from models.coupon import Coupon, CouponDiscountType, CouponScope
from models.credits import CreditTransactionType
from utils.payment import generate_payment_token
from models.logs.payment_log import PaymentLog
from schemas.payment import ValidateCouponResponse

logger = logging.getLogger(__name__)

class PaymentService:
    
    def get_all_plans(self, db: Session) -> Dict[str, list]:
        """Fetches all plans, structured for the pricing page."""
        plans = db.query(SubscriptionPlan).filter(SubscriptionPlan.price >= 0).all()
        
        return {
            "monthly_plans": [p for p in plans if p.billing_cycle == BillingCycle.MONTHLY],
            "annual_plans": [p for p in plans if p.billing_cycle == BillingCycle.ANNUAL]
        }

    def _validate_and_calculate_discount(
        self, 
        db: Session, 
        plan: SubscriptionPlan, 
        coupon_code: str
    ) -> Tuple[Coupon, float, float]:
        """
        Server-side validation and calculation logic.
        Returns (coupon_obj, discount_applied, final_amount)
        Raises HTTPException if invalid.
        """
        original_amount = plan.price
        
        # 1. Find Coupon (case-insensitive)
        coupon = db.query(Coupon).filter(func.upper(Coupon.code) == coupon_code.upper()).first()
        
        if not coupon:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Coupon code not found.")
            
        # 2. Check Validity
        if not coupon.is_active:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Coupon is no longer active.")
        
        # --- FIX 2: USE 'timezone.utc' DIRECTLY ---
        if datetime.now(timezone.utc) > coupon.expiry_date:
        # --- END FIX ---
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Coupon has expired.")
            
        if coupon.times_used >= coupon.usage_limit:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Coupon has reached its usage limit.")
            
        # 3. Check Scope
        if (coupon.applicable_cycle != CouponScope.ALL and
            coupon.applicable_cycle.value != plan.billing_cycle.value):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"This coupon is not valid for a {plan.billing_cycle.value.lower()} plan."
            )
            
        # 4. Calculate Discount
        discount_applied = 0.0
        if coupon.discount_type == CouponDiscountType.PERCENTAGE:
            discount_applied = original_amount * (coupon.discount_value / 100)
        elif coupon.discount_type == CouponDiscountType.FIXED_AMOUNT:
            discount_applied = coupon.discount_value
            
        final_amount = max(0, original_amount - discount_applied) # Ensure price doesn't go below 0
        
        return (coupon, discount_applied, final_amount)

    def get_validated_coupon_data(
        self, 
        db: Session, 
        plan_id: int, 
        coupon_code: str
    ) -> ValidateCouponResponse:
        """
        Performs a pre-check for the user on the checkout page.
        """
        plan = db.query(SubscriptionPlan).get(plan_id)
        if not plan:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plan not found.")
        
        if plan.price == 0:
            return ValidateCouponResponse(
                is_valid=False,
                message="Coupons cannot be applied to this plan.",
                original_amount=plan.price,
                discount_applied=0,
                final_amount=plan.price
            )

        try:
            _, discount_applied, final_amount = self._validate_and_calculate_discount(db, plan, coupon_code)
            
            return ValidateCouponResponse(
                is_valid=True,
                message="Coupon applied successfully!",
                original_amount=plan.price,
                discount_applied=round(discount_applied, 2),
                final_amount=round(final_amount, 2)
            )
        except HTTPException as e:
            return ValidateCouponResponse(
                is_valid=False,
                message=e.detail,
                original_amount=plan.price,
                discount_applied=0,
                final_amount=plan.price
            )

    def initiate_payment_request(
        self, 
        db: Session, 
        current_user: User, 
        plan_id: int, 
        coupon_code: Optional[str]
    ) -> Dict:
        """
        Securely initiates a payment.
        This re-validates everything on the server.
        """
        plan = db.query(SubscriptionPlan).get(plan_id)
        if not plan:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subscription plan not found.")
        
        if plan.price == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, 
                detail="This plan cannot be purchased. Please contact sales."
            )

        original_amount = plan.price
        final_amount = original_amount
        discount_applied = 0.0
        applied_coupon = None

        if coupon_code:
            try:
                coupon, discount, amount = self._validate_and_calculate_discount(db, plan, coupon_code)
                applied_coupon = coupon
                discount_applied = discount
                final_amount = amount
            except HTTPException as e:
                logger.warning(f"User {current_user.id} tried to use invalid coupon {coupon_code}: {e.detail}")
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid coupon: {e.detail}")

        amount_str = str(int(final_amount)) 
        
        txn_id = f"TXN-{current_user.id}-{int(time.time())}"
        consumer_id = f"c{current_user.id}{uuid.uuid4().hex[:10]}"
        device_id = "WEBSH2"

        # 1. Create the payment record with full discount details
        new_payment = Payment(
            user_id=current_user.id,
            subscription_plan_id=plan.id,
            coupon_id=applied_coupon.id if applied_coupon else None,
            original_amount=original_amount,
            amount_discounted=discount_applied,
            amount=final_amount,
            status=PaymentStatus.PENDING,
            provider_transaction_id=txn_id,
            payment_provider="Worldline"
        )
        db.add(new_payment)
        db.commit()
        db.refresh(new_payment)
        
        # 2. Increment coupon usage (if used)
        if applied_coupon:
            applied_coupon.times_used += 1
            db.add(applied_coupon)
            db.commit()

        # 3. Prepare the request payload
        token_data_parts = [
            settings.PAYNIMO_MERCHANT_ID, txn_id, amount_str, "", consumer_id, "",
            current_user.email, "", "", "", "", "", "", "", "", ""
        ]
        token = generate_payment_token(
            data_parts=token_data_parts,
            salt=settings.PAYNIMO_ENCRYPTION_KEY,
            device_id=device_id
        )
        req_json = {
            "features": { "enableMerTxnDetails": True },
            "consumerData": {
                "deviceId": device_id, "token": token,
                "returnUrl": f"{settings.BACKEND_URL}/api/payment/callback",
                "responseHandler": "handleResponse", "paymentMode": "all",
                "merchantId": settings.PAYNIMO_MERCHANT_ID, "currency": "INR",
                "consumerId": consumer_id, "consumerEmailId": current_user.email,
                "txnId": txn_id,
                "items": [{"itemId": settings.PAYNIMO_SCHEME.lower(), "amount": amount_str, "comAmt": "0"}]
            }
        }
        
        # 4. Log the request
        initiation_log = PaymentLog(
            payment_id=new_payment.id, log_type="initiation_request",
            request_payload=req_json, response_payload=None
        )
        db.add(initiation_log)
        db.commit()
        
        return {"worldline_request_json": req_json, "payment_id": new_payment.id}

    def handle_payment_callback(self, db: Session, response_msg: str) -> dict:
        """
        Handles the callback and activates the correct subscription plan.
        """
        txn_id = None
        payment = None
        try:
            parts = response_msg.split('|')
            if len(parts) < 4: raise ValueError("Incomplete callback data received.")
            
            txn_id = parts[3]
            payment = db.query(Payment).filter(Payment.provider_transaction_id == txn_id).with_for_update().first()
            if not payment: raise ValueError(f"Payment record not found for txn_id: {txn_id}")

            if payment.status != PaymentStatus.PENDING:
                logger.warning(f"Duplicate callback received for processed txn_id: {txn_id}")
                return {"status": "already_processed", "txn_id": txn_id}

            callback_log = PaymentLog(
                payment_id=payment.id, log_type="callback_response",
                request_payload=None, response_payload={"raw_message": response_msg}
            )
            db.add(callback_log)
            db.commit()

            if len(parts) < 16: raise ValueError("Incomplete callback data for hash verification.")
            
            received_hash = parts[15]
            calculated_hash = generate_payment_token(parts[:-1], settings.PAYNIMO_ENCRYPTION_KEY, "WEBSH2")

            if calculated_hash != received_hash:
                payment.status = PaymentStatus.FAILED
                db.commit()
                return {"status": "failure", "error": "Hash mismatch", "txn_id": txn_id}

            status_code = parts[0]
            if status_code == "0300": # Success
                payment.status = PaymentStatus.SUCCESS
                user = payment.user
                
                plan = payment.plan 
                if not plan:
                    raise Exception(f"Could not find plan linked to payment ID {payment.id}")

                # 1. Activate Premium
                user.is_premium = True
                user.subscription_active = True
                user.subscription_plan_id = plan.id 
                user.subscription_expiry = datetime.utcnow() + timedelta(days=plan.duration_days)
                
                # --- 🟢 CRITICAL FIX: DISABLE TRIAL MODE ---
                # This ensures the 'verify_trial_active' dependency doesn't block them anymore.
                if user.is_trial:
                    user.is_trial = False
                    user.trial_end = None
                    logger.info(f"User {user.id} upgraded from Trial to Paid.")
                # -------------------------------------------
                
                if plan.credits_included > 0:
                    from services.subscription.credit import credit_service
                    
                    credit_service._change_credits(
                        db=db,
                        user=user,
                        amount=plan.credits_included,
                        transaction_type=CreditTransactionType.PURCHASE_APPLIED,
                        description=f"Credits included with {plan.name} purchase."
                    )
                    logger.info(f"Granted {plan.credits_included} credits to user {user.id} for purchase.")

                db.commit()
                return {"status": "success", "txn_id": txn_id}
            else: # Failure or Aborted
                payment.status = PaymentStatus.FAILED
                db.commit()
                return {"status": "failure", "txn_id": txn_id, "error": parts[2]}
        except Exception as e:
            logger.error(f"Error during payment callback handling: {e}", exc_info=True)
            if payment:
                payment.status = PaymentStatus.FAILED
                error_log = PaymentLog(
                    payment_id=payment.id, log_type="callback_error",
                    request_payload=None, response_payload={"error": str(e), "raw_message": response_msg}
                )
                db.add(error_log)
                db.commit()
            return {"status": "failure", "error": "Internal server error", "txn_id": txn_id}

    # =================================================================
    # PayGlocal — International Payments
    # =================================================================

    def initiate_payglocal_payment(
        self,
        db: Session,
        current_user: User,
        plan_id: int,
        coupon_code: Optional[str],
        country_code: str,
        currency_code: str = "USD",
    ) -> Dict:
        """
        Initiates an international payment via PayGlocal.
        Returns a redirect_url for the user to complete payment.
        """
        plan = db.query(SubscriptionPlan).get(plan_id)
        if not plan:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subscription plan not found.")

        if plan.price == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This plan cannot be purchased. Please contact sales."
            )

        original_amount = plan.price
        final_amount = original_amount
        discount_applied = 0.0
        applied_coupon = None

        if coupon_code:
            try:
                coupon, discount, amount = self._validate_and_calculate_discount(db, plan, coupon_code)
                applied_coupon = coupon
                discount_applied = discount
                final_amount = amount
            except HTTPException as e:
                logger.warning(f"User {current_user.id} tried invalid coupon {coupon_code}: {e.detail}")
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid coupon: {e.detail}")

        # --- Currency Conversion Logic ---
        if plan.currency.upper() == "INR" and currency_code.upper() == "USD":
            # Using a static exchange rate for now (e.g., 1 USD = 83 INR)
            exchange_rate = 83.0
            final_amount = final_amount / exchange_rate
        # ---------------------------------

        merchant_order_id = f"PG-{current_user.id}-{int(time.time())}"

        # 1. Create payment record
        new_payment = Payment(
            user_id=current_user.id,
            subscription_plan_id=plan.id,
            coupon_id=applied_coupon.id if applied_coupon else None,
            original_amount=original_amount,
            amount_discounted=discount_applied,
            amount=final_amount,
            status=PaymentStatus.PENDING,
            provider_transaction_id=merchant_order_id,
            payment_provider="PayGlocal",
        )
        db.add(new_payment)
        db.commit()
        db.refresh(new_payment)

        # 2. Increment coupon usage (if used)
        if applied_coupon:
            applied_coupon.times_used += 1
            db.add(applied_coupon)
            db.commit()

        # 3. Build PayGlocal payload
        payload = {
            "merchantTxnId": merchant_order_id,
            "paymentData": {
                "totalAmount": str(round(final_amount, 2)),
                "txnCurrency": currency_code
            },
            "merchantCallbackURL": f"{settings.BACKEND_URL}/api/payglocal/webhook"
        }

        # 4. Call PayGlocal API
        from utils.payglocal import payglocal_crypto
        try:
            pg_response = payglocal_crypto.initiate_payment(payload)
        except Exception as e:
            logger.error(f"PayGlocal API call failed: {e}", exc_info=True)
            payment_error_log = PaymentLog(
                payment_id=new_payment.id, log_type="payglocal_api_error",
                request_payload=payload, response_payload={"error": str(e)}
            )
            db.add(payment_error_log)
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Failed to connect to PayGlocal. Please try again."
            )

        # 5. Save gid and log the exchange
        new_payment.gid = pg_response.get("gid")
        db.commit()

        initiation_log = PaymentLog(
            payment_id=new_payment.id, log_type="payglocal_initiation",
            request_payload=payload, response_payload=pg_response
        )
        db.add(initiation_log)
        db.commit()

        redirect_url = pg_response.get("data", {}).get("redirectUrl")
        if not redirect_url:
            logger.error(f"PayGlocal response missing redirectUrl: {pg_response}")
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="PayGlocal did not return a payment page URL."
            )

        return {
            "redirect_url": redirect_url,
            "payment_id": new_payment.id,
            "gid": pg_response.get("gid"),
        }

    def handle_payglocal_webhook(self, db: Session, webhook_body: dict, jws_token: str) -> dict:
        """
        Handles a PayGlocal webhook notification.
        Verifies JWS signature, then activates subscription on success.
        """
        merchant_txn_id = None
        payment = None
        try:
            # 1. Verify JWS signature
            from utils.payglocal import payglocal_crypto
            if jws_token and not payglocal_crypto.verify_webhook_jws(jws_token):
                logger.error("PayGlocal webhook JWS verification FAILED!")
                return {"status": "failure", "error": "Signature verification failed"}

            # 2. Extract transaction info
            gid = webhook_body.get("gid")
            merchant_txn_id = webhook_body.get("merchantTxnId")
            status_code = webhook_body.get("status")  # SENT_FOR_CAPTURE, CAPTURED, FAILED, etc.

            # 3. Find payment record
            payment = db.query(Payment).filter(
                Payment.provider_transaction_id == merchant_txn_id
            ).with_for_update().first()

            if not payment:
                logger.error(f"PayGlocal: Payment not found for merchantTxnId: {merchant_txn_id}")
                return {"status": "failure", "error": "Payment not found"}

            if payment.status != PaymentStatus.PENDING:
                logger.warning(f"PayGlocal: Duplicate webhook for processed txn: {merchant_txn_id}")
                return {"status": "already_processed", "txn_id": merchant_txn_id}

            # 4. Log webhook
            callback_log = PaymentLog(
                payment_id=payment.id, log_type="payglocal_webhook",
                request_payload=None, response_payload=webhook_body
            )
            db.add(callback_log)
            db.commit()

            # 5. Process based on status
            if status_code in ("SENT_FOR_CAPTURE", "CAPTURED", "SUCCESS"):
                payment.status = PaymentStatus.SUCCESS
                payment.gid = gid
                user = payment.user
                plan = payment.plan

                if not plan:
                    raise Exception(f"Could not find plan linked to payment ID {payment.id}")

                # Activate Premium (same logic as Worldline)
                user.is_premium = True
                user.subscription_active = True
                user.subscription_plan_id = plan.id
                user.subscription_expiry = datetime.utcnow() + timedelta(days=plan.duration_days)

                if user.is_trial:
                    user.is_trial = False
                    user.trial_end = None
                    logger.info(f"User {user.id} upgraded from Trial to Paid via PayGlocal.")

                if plan.credits_included > 0:
                    from services.subscription.credit import credit_service
                    credit_service._change_credits(
                        db=db, user=user,
                        amount=plan.credits_included,
                        transaction_type=CreditTransactionType.PURCHASE_APPLIED,
                        description=f"Credits included with {plan.name} purchase (PayGlocal)."
                    )
                    logger.info(f"Granted {plan.credits_included} credits to user {user.id} via PayGlocal.")

                db.commit()
                return {"status": "success", "txn_id": merchant_txn_id}
            else:
                payment.status = PaymentStatus.FAILED
                db.commit()
                return {"status": "failure", "txn_id": merchant_txn_id, "error": status_code}

        except Exception as e:
            logger.error(f"PayGlocal webhook error: {e}", exc_info=True)
            if payment:
                payment.status = PaymentStatus.FAILED
                error_log = PaymentLog(
                    payment_id=payment.id, log_type="payglocal_webhook_error",
                    request_payload=None, response_payload={"error": str(e), "body": webhook_body}
                )
                db.add(error_log)
                db.commit()
            return {"status": "failure", "error": "Internal server error", "txn_id": merchant_txn_id}

payment_service = PaymentService()