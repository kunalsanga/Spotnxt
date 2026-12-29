from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

# --- Application Imports ---
from db.session import get_async_db
from models.user import User
from models.admin import AdminUser
from schemas.admin.credits import AdminCreditPayload
from services.auth import get_current_admin_user_async
from services.subscription.credit import credit_service
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import APIRouter, Depends

router = APIRouter(prefix="/admin", tags=["Admin"])


@router.post("/grant-credits", status_code=status.HTTP_200_OK)
async def grant_credits_to_user(
    payload: AdminCreditPayload,
    db: AsyncSession = Depends(get_async_db),
    admin_user: User = Depends(get_current_admin_user_async) # Protects the endpoint
):
    """
    [ADMIN ONLY] Grants a specified amount of credits to a user's account
    and creates a corresponding transaction log.
    """
    # Find the target user in the database
    stmt = select(User).filter(User.email == payload.user_email)
    result = await db.execute(stmt)
    target_user = result.scalar_one_or_none()

    if not target_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"User with email {payload.user_email} not found."
        )

    # Use the existing credit service to grant the credits
    await credit_service.grant_credits(
        db=db,
        user=target_user,
        amount=payload.amount,
        description=payload.description or f"Granted by admin {admin_user.email}"
    )
    
    await db.commit()
    await db.refresh(target_user)

    return {
        "message": f"Successfully granted {payload.amount} credits to {target_user.email}.",
        "newUserBalance": target_user.credits,
    }



# Need to import TestLoginRequest and create_access_token
from schemas.auth import TestLoginRequest
from services.auth import create_access_token
from fastapi import HTTPException, status

@router.post("/auth/impersonate-token", summary="[ADMIN] Generate Token for User Debugging")
async def get_impersonation_token(
    payload: TestLoginRequest, 
    db: AsyncSession = Depends(get_async_db), 
    admin_user: AdminUser = Depends(get_current_admin_user_async)
):
    """
    Generate a token for a target user to debug/impersonate them.
    """
    # Async query
    result = await db.execute(select(User).where(User.email == payload.email))
    target_user = result.scalars().first()

    if not target_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No user found with the email: {payload.email}"
        )
    
    access_token = create_access_token(user_id=target_user.id)
    
    return {
        "message": f"Impersonation token generated for user '{target_user.full_name}' by admin '{admin_user.full_name}'",
        "impersonated_user_id": target_user.id,
        "access_token": access_token
    } 
