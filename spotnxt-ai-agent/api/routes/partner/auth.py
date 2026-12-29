# api/routes/partner/auth.py
"""
Partner Portal Authentication Routes.
Handles login, profile, and password management for channel partners.
"""
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from db.session import get_db
from models.partner import Partner
from services.auth import create_access_token, get_current_partner
from utils.security import verify_password, get_password_hash
from schemas.partner.auth import (
    PartnerLogin, PartnerChangePassword, PartnerProfileUpdate,
    PartnerProfileResponse, PartnerTokenResponse
)

router = APIRouter(prefix="/partner/auth", tags=["Partner Auth"])


@router.post("/login", response_model=PartnerTokenResponse)
def partner_login(payload: PartnerLogin, db: Session = Depends(get_db)):
    """
    Partner portal login.
    Checks 'partners' table and issues a JWT with type='partner'.
    """
    partner = db.query(Partner).filter(Partner.email == payload.email).first()

    if not partner:
        raise HTTPException(status_code=401, detail="Invalid credentials")

    if not partner.hashed_password:
        raise HTTPException(
            status_code=401,
            detail="Account not activated. Please check your email for the activation link."
        )

    if not verify_password(payload.password, partner.hashed_password):
        raise HTTPException(status_code=401, detail="Invalid credentials")

    if not partner.is_active:
        raise HTTPException(status_code=403, detail="Partner account is inactive. Contact admin.")

    # Update last login
    partner.last_login = datetime.now(timezone.utc)
    db.commit()

    # Generate partner JWT
    access_token = create_access_token(
        user_id=partner.id,
        additional_claims={"type": "partner"}
    )

    return {
        "access_token": access_token,
        "token_type": "bearer",
        "partner": partner
    }


@router.get("/me", response_model=PartnerProfileResponse)
def get_partner_profile(
    partner: Partner = Depends(get_current_partner)
):
    """Get the current partner's profile."""
    return partner


@router.post("/change-password")
def change_partner_password(
    payload: PartnerChangePassword,
    db: Session = Depends(get_db),
    partner: Partner = Depends(get_current_partner)
):
    """Change the current partner's password."""
    if not partner.hashed_password:
        raise HTTPException(status_code=400, detail="No password set. Contact admin.")

    if not verify_password(payload.current_password, partner.hashed_password):
        raise HTTPException(status_code=400, detail="Current password is incorrect.")

    if len(payload.new_password) < 8:
        raise HTTPException(status_code=400, detail="New password must be at least 8 characters.")

    partner.hashed_password = get_password_hash(payload.new_password)
    db.commit()

    return {"message": "Password changed successfully."}


@router.put("/profile", response_model=PartnerProfileResponse)
def update_partner_profile(
    payload: PartnerProfileUpdate,
    db: Session = Depends(get_db),
    partner: Partner = Depends(get_current_partner)
):
    """Update the current partner's profile and banking details."""
    if payload.name is not None:
        partner.name = payload.name
    if payload.phone is not None:
        partner.phone = payload.phone
    if payload.company_name is not None:
        partner.company_name = payload.company_name
    if payload.bank_account_name is not None:
        partner.bank_account_name = payload.bank_account_name
    if payload.bank_account_number is not None:
        partner.bank_account_number = payload.bank_account_number
    if payload.bank_ifsc is not None:
        partner.bank_ifsc = payload.bank_ifsc
    if payload.upi_id is not None:
        partner.upi_id = payload.upi_id

    db.commit()
    db.refresh(partner)

    return partner
