import logging
import string
import random
from sqlalchemy.orm import Session
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func, select
from fastapi import HTTPException, status
from typing import Optional # Ensure Optional is imported

# --- Application Imports ---
from models.user import User
from models.credits import CreditTransaction, CreditTransactionType
from models.agent_task import AgentTask
from config import settings, FEATURE_CREDIT_COSTS, DEFAULT_TASK_COST

# --- Module-level logger ---
logger = logging.getLogger(__name__)

# --- Constants for credit amounts ---
SIGNUP_CREDITS = 2
REFERRAL_REFERRER_CREDITS = 5
REFERRAL_REFEREE_CREDITS = 2
# TASK_CREDIT_COST is deprecated in favor of FEATURE_CREDIT_COSTS

class CreditService:
    """
    Handles all business logic related to user credits and referrals.
    """

    # === Main Asynchronous Methods (for new features) ===

    async def check_and_deduct_for_task(
        self,
        db: AsyncSession,
        user: User,
        feature_type: str = "ANALYSIS"
    ) -> int:
        """
        Atomically checks for sufficient credits for a SPECIFIC FEATURE and deducts them.
        Returns the cost deducted.
        """
        cost = self.get_feature_cost(feature_type)
        
        # Step 1: Lock the user row
        user_to_update = await db.get(User, user.id, with_for_update=True)
        if not user_to_update:
            logger.error(f"User {user.id} not found for credit check.")
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

        # Step 2: Skip if cost is 0
        if cost <= 0:
            logger.info(f"FREE FEATURE | UserID: {user_to_update.id} | Feature: {feature_type}")
            return 0

        # Step 3: Perform the credit check WITHIN the transaction
        if user_to_update.credits < cost:
            logger.warning(
                f"INSUFFICIENT CREDITS | UserID: {user_to_update.id} attempted {feature_type}. "
                f"Required: {cost}, Balance: {user_to_update.credits}"
            )
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail=f"You have insufficient credits ({user_to_update.credits}) for {feature_type}. This requires {cost} credits. Please upgrade.",
            )

        # Step 4: Deduct credits and log transaction (using helper)
        initial_balance = user_to_update.credits

        # Step 5: Log the successful transaction
        logger.info(
            f"CREDIT DEDUCTION | UserID: {user_to_update.id} | Feature: {feature_type} | "
            f"Initial Balance: {initial_balance} | Cost: {cost} | New Balance: {user_to_update.credits}"
        )
        
        # Step 6: Create transaction record (Using ADMIN_GRANT as the DB type for compatibility)
        await self._change_credits_async(
            db=db,
            user=user_to_update,
            amount=-cost,
            transaction_type=CreditTransactionType.ADMIN_GRANT,
            description=f"AI Feature Deduction: {feature_type}"
        )
        
        await db.flush()
        return cost

    def get_feature_cost(self, feature_type: str) -> int:
        """Helper to get cost from config."""
        return FEATURE_CREDIT_COSTS.get(feature_type, DEFAULT_TASK_COST)

    async def refund_credits_for_task(
        self,
        db: AsyncSession,
        task_id: str,
        user_id: int,
        description: str = "Task failed — automated refund"
    ) -> bool:
        """
        Refunds credits if a background task failed.
        Identifies the cost from the task record or transaction history.
        """
        logger.info(f"🔄 Attempting refund for Task {task_id} (User {user_id})")
        
        # 1. Fetch the task to determine what was used
        task = await db.get(AgentTask, task_id)
        if not task:
            logger.error(f"Refund failed: Task {task_id} not found.")
            return False

        # 2. Get the user
        user = await db.get(User, user_id, with_for_update=True)
        if not user:
            logger.error(f"Refund failed: User {user_id} not found.")
            return False

        # 3. Determine amount to refund
        # We check the task type to know how much was deducted
        amount_to_refund = self.get_feature_cost(task.task_type)
        
        if amount_to_refund <= 0:
            logger.info(f"No refund needed for free task type {task.task_type}")
            return False

        # 4. Perform refund
        initial_balance = user.credits
        user.credits += amount_to_refund
        
        # 5. Log transaction
        db_credit_tx = CreditTransaction(
            user_id=user.id,
            amount=amount_to_refund,
            transaction_type=CreditTransactionType.ADMIN_GRANT, # Or define a REFUND type
            description=f"REFUND | {description} | TaskType: {task.task_type}"
        )
        db.add(db_credit_tx)
        
        logger.info(
            f"💰 REFUND SUCCESS | UserID: {user.id} | Task: {task_id} | "
            f"Amount: +{amount_to_refund} | New Balance: {user.credits}"
        )
        
        await db.commit()
        return True
        
    
    async def grant_credits(
        self,
        db: AsyncSession,
        user: User,
        amount: int,
        description: str
    ):
        """
        ASYNC VERSION: Grants credits to a user, typically by an administrator.
        Logs the transaction with the ADMIN_GRANT type.
        """
        if amount <= 0:
            raise ValueError("Amount to grant must be positive.")

        await self._change_credits_async(
            db=db,
            user=user,
            amount=amount,
            transaction_type=CreditTransactionType.ADMIN_GRANT,
            description=description or f"Manual grant of {amount} credits by an admin."
        )

    # === Asynchronous Helper Methods ===

    async def _change_credits_async(
        self,
        db: AsyncSession,
        user: User,
        amount: int,
        transaction_type: CreditTransactionType,
        description: str
    ):
        """
        An async central helper to add or deduct credits and log the transaction.
        This also participates in an existing transaction.
        """
        user.credits += amount
        db_credit_tx = CreditTransaction(
            user_id=user.id,
            amount=amount,
            transaction_type=transaction_type,
            description=description
        )
        db.add(db_credit_tx)

    # ... inside class CreditService ...

    def apply_trial_credits(self, db: Session, user: User, amount: int = 20):
        """
        Grants the initial batch of credits for the 7-day trial.
        Default is 50 credits (approx 50 AI tasks).
        """
        # 1. Check if they already got a trial bonus (prevent duplicates)
        existing_bonus = db.query(CreditTransaction).filter(
            CreditTransaction.user_id == user.id,
            CreditTransaction.transaction_type == CreditTransactionType.TRIAL_BONUS
        ).first()

        if existing_bonus:
            return

        # 2. Grant the credits
        self._change_credits(
            db=db,
            user=user,
            amount=amount,
            transaction_type=CreditTransactionType.TRIAL_BONUS,
            description=f"7-Day Free Trial Allowance ({amount} credits)."
        )
        logger.info(f"🎁 Granted {amount} trial credits to user {user.id}")
    # === Synchronous Methods (for legacy routes / referral route) ===

    def get_referral_stats(self, db: Session, user: User):
        """
        Gets the referral statistics for a given user.
        (For the /api/referrals/me route)
        """
        # 1. Get the user's referral code.
        # Ensure the user has one, creating it if not.
        if not user.referral_code:
            try:
                user.referral_code = self._generate_unique_referral_code(db)
                db.add(user)
                db.commit()
                db.refresh(user)
            except Exception as e:
                logger.error(f"Failed to create referral code for user {user.id}: {e}")
                db.rollback()
                # Return zeros if we can't generate a code
                return {
                    "referral_code": None,
                    "total_referrals": 0,
                    "total_credits_earned": 0,
                    "referral_bonus_per_person": REFERRAL_REFERRER_CREDITS
                }

        # 2. Get the count of users who signed up with this code.
        referral_count = db.query(User).filter(User.referred_by == user.referral_code).count()

        # 3. Get the total credits earned from referrals.
        # We use func.sum and filter by the specific transaction type.
        total_credits_earned = db.query(func.sum(CreditTransaction.amount)).filter(
            CreditTransaction.user_id == user.id,
            CreditTransaction.transaction_type == CreditTransactionType.REFERRAL_BONUS
        ).scalar() or 0  # .scalar() returns None if no transactions, so we use 'or 0'

        # 4. Return the data in a structured response.
        return {
            "referral_code": user.referral_code,
            "total_referrals": referral_count,
            "total_credits_earned": total_credits_earned,
            "referral_bonus_per_person": REFERRAL_REFERRER_CREDITS
        }

    def assign_referral_code(self, db: Session, user: User) -> str:
        """
        Assigns a unique referral code to a user if they don't already have one.
        (For the Google Auth callback)
        """
        # If user already has a code (e.g., from a previous login), just return it
        if user.referral_code:
            return user.referral_code

        try:
            # Use the existing helper function to create a unique code
            new_code = self._generate_unique_referral_code(db)
            user.referral_code = new_code
            db.add(user)
            db.commit()
            db.refresh(user)
            logger.info(f"Assigned new referral code {new_code} to user {user.id}")
            return new_code
        except Exception as e:
            logger.error(f"Failed to assign referral code to user {user.id}: {e}")
            db.rollback()
            # Return None, so the login process can continue even if code generation fails
            return None

    def apply_signup_bonus(self, db: Session, user: User):
        """
        Grants the one-time signup bonus to a new user.
        Checks to prevent duplicate bonuses.
        (For the Google Auth callback)
        """
        # 1. Check if a signup bonus has already been applied
        existing_bonus = db.query(CreditTransaction).filter(
            CreditTransaction.user_id == user.id,
            CreditTransaction.transaction_type == CreditTransactionType.SIGNUP
        ).first()

        if existing_bonus:
            logger.info(f"User {user.id} already received signup bonus. Skipping.")
            return

        # 2. Apply the bonus using the existing helper
        try:
            self._change_credits(
                db=db,
                user=user,
                amount=SIGNUP_CREDITS,
                transaction_type=CreditTransactionType.SIGNUP,
                description=f"One-time signup bonus of {SIGNUP_CREDITS} credits."
            )
            # No commit here, auth service will commit
            logger.info(f"Applied {SIGNUP_CREDITS} signup bonus to user {user.id}")
        except Exception as e:
            logger.error(f"Failed to apply signup bonus for user {user.id}: {e}")
            # No rollback here, let auth service handle it

    def apply_referral_rewards(self, db: Session, new_user: User, referral_code: str):
        """
        Grants credits to both the new user (referee) and the existing user (referrer).
        (This is the new method that was missing for the Google Auth callback)
        """
        try:
            # 1. Find the referrer (the person who owns the code)
            referrer = db.query(User).filter(User.referral_code == referral_code).first()
            if not referrer:
                logger.warning(f"Invalid referral code '{referral_code}' used by user {new_user.id}. No rewards applied.")
                return

            # 2. Grant credits to the new user (referee)
            self._change_credits(
                db=db,
                user=new_user,
                amount=REFERRAL_REFEREE_CREDITS,
                transaction_type=CreditTransactionType.REFERRAL_BONUS,
                description=f"Bonus for signing up with code {referral_code}."
            )
            
            # 3. Grant credits to the existing user (referrer)
            self._change_credits(
                db=db,
                user=referrer,
                amount=REFERRAL_REFERRER_CREDITS,
                transaction_type=CreditTransactionType.REFERRAL_BONUS,
                description=f"Referral bonus for {new_user.email} signing up."
            )
            
            logger.info(f"Applied referral rewards: {REFERRAL_REFEREE_CREDITS} to {new_user.id} and {REFERRAL_REFERRER_CREDITS} to {referrer.id}")
            # No commit here, let the auth service handle the final commit.
        except Exception as e:
            logger.error(f"Failed to apply referral rewards for code {referral_code}: {e}")
            # No rollback, let auth service handle it.

    # === Synchronous Helper Methods ===

    def _generate_unique_referral_code(self, db: Session, size: int = 8) -> str:
        """Generates a unique referral code."""
        while True:
            chars = string.ascii_uppercase + string.digits
            code = ''.join(random.choice(chars) for _ in range(size))
            if not db.query(User).filter(User.referral_code == code).first():
                return code

    def _change_credits(
        self,
        db: Session,
        user: User,
        amount: int,
        transaction_type: CreditTransactionType,
        description: str
    ):
        """
        Synchronous helper to modify credits and log the transaction.
        """
        user.credits += amount
        db_credit_tx = CreditTransaction(
            user_id=user.id,
            amount=amount,
            transaction_type=transaction_type,
            description=description
        )
        db.add(db_credit_tx)

# Create a single, importable instance of the service for use across the application
credit_service = CreditService()