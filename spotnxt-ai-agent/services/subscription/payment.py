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
from models.coupon_usage import CouponUsage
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
        coupon_code: str,
        user_id: Optional[int] = None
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
            
        # 5. Check per-user usage (one coupon per user)
        if user_id:
            existing_usage = db.query(CouponUsage).filter(
                CouponUsage.coupon_id == coupon.id,
                CouponUsage.user_id == user_id
            ).first()
            if existing_usage:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="You have already used this coupon."
                )
            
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
        coupon_code: str,
        user_id: Optional[int] = None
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
            _, discount_applied, final_amount = self._validate_and_calculate_discount(db, plan, coupon_code, user_id=user_id)
            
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
                coupon, discount, amount = self._validate_and_calculate_discount(db, plan, coupon_code, user_id=current_user.id)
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
            
            # Record per-user coupon usage
            coupon_usage = CouponUsage(
                coupon_id=applied_coupon.id,
                user_id=current_user.id,
                payment_id=new_payment.id
            )
            db.add(coupon_usage)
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

    def _rollback_coupon_usage(self, db: Session, payment: Payment):
        """Rollback coupon usage counter and usage record when a payment fails."""
        if payment.coupon_id:
            coupon = db.query(Coupon).filter(Coupon.id == payment.coupon_id).first()
            if coupon and coupon.times_used > 0:
                coupon.times_used -= 1
            db.query(CouponUsage).filter(CouponUsage.payment_id == payment.id).delete()
            logger.info(f"Rolled back coupon usage for payment {payment.id}, coupon {payment.coupon_id}")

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
                self._rollback_coupon_usage(db, payment)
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

                # --- 🤝 CHANNEL PARTNER COMMISSION ---
                # Automatically calculate commission if user was referred by a partner
                try:
                    from services.partner_commission import commission_service
                    commission_service.calculate_commission(db, payment, user)
                except Exception as comm_err:
                    logger.error(f"⚠️ Commission calculation failed for payment {payment.id}: {comm_err}")
                # ─────────────────────────────────────

                db.commit()
                return {"status": "success", "txn_id": txn_id}
            else: # Failure or Aborted
                payment.status = PaymentStatus.FAILED
                self._rollback_coupon_usage(db, payment)
                db.commit()
                return {"status": "failure", "txn_id": txn_id, "error": parts[2]}
        except Exception as e:
            logger.error(f"Error during payment callback handling: {e}", exc_info=True)
            if payment:
                payment.status = PaymentStatus.FAILED
                self._rollback_coupon_usage(db, payment)
                error_log = PaymentLog(
                    payment_id=payment.id, log_type="callback_error",
                    request_payload=None, response_payload={"error": str(e), "raw_message": response_msg}
                )
                db.add(error_log)
                db.commit()
            return {"status": "failure", "error": "Internal server error", "txn_id": txn_id}

payment_service = PaymentService()