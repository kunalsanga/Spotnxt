# services/auth.py
import requests
from sqlalchemy.orm import Session
from datetime import datetime, timedelta
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import jwt, JWTError

# --- Import your models and settings ---
from models.user import User
from models.meta.ad_accounts import MetaAdAccount, MetaOAuthAccount
from config import settings
from db.session import get_db # <-- ADDED: Needed for the dependency
from services.subscription.credit import credit_service

# ==============================================================================
# --- START: MISSING AUTHENTICATION LOGIC ---
# This is the standard FastAPI pattern for handling token validation.
# ==============================================================================

# This scheme will look for the 'Authorization: Bearer <token>' header in requests.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="token")

def get_current_user(
    token: str = Depends(oauth2_scheme), 
    db: Session = Depends(get_db)
) -> User:
    """
    Decodes the JWT token to get the user_id, then retrieves the user from the DB.
    This function is a FastAPI dependency, ensuring that endpoints are protected.
    """
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(
            token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM]
        )
        user_id: int = payload.get("user_id")
        if user_id is None:
            raise credentials_exception
    except JWTError:
        raise credentials_exception
        
    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        raise credentials_exception
    
    return user
    


# ==============================================================================
# --- END: MISSING AUTHENTICATION LOGIC ---
# ==============================================================================


def create_access_token(user_id: int, additional_claims: dict = None) -> str:
    """
    Creates a new JWT access token.
    Now supports additional claims for Admin Auth (e.g., role, type).
    """
    expire = datetime.utcnow() + timedelta(minutes=settings.JWT_EXPIRATION_MINUTES)
    to_encode = {"user_id": user_id, "exp": expire}
    
    if additional_claims:
        to_encode.update(additional_claims)
        
    encoded_jwt = jwt.encode(
        to_encode, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM
    )
    return encoded_jwt



# Import AdminUser inside functions to avoid circular imports at top level if needed
# or better, do lazy import.

async def get_current_admin_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db)
):
    """
    Decodes JWT and returns the current ADMIN User object.
    Checks `admin_users` table.
    NOTE: This uses SYNC Session. For async routes, use get_current_admin_user_async.
    """
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate admin credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    
    try:
        payload = jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
        user_id: int = payload.get("user_id")
        token_type: str = payload.get("type", "client")
        
        if user_id is None or token_type != "admin":
            raise credentials_exception
            
    except JWTError:
        raise credentials_exception
        
    # Lazy import to avoid circular dependency
    from models.admin import AdminUser 
    
    admin = db.query(AdminUser).filter(AdminUser.id == user_id).first()
    if admin is None:
        raise credentials_exception
        
    return admin


# --- ASYNC VERSION for async routes ---
from db.session import get_async_db
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

async def get_current_admin_user_async(
    token: str = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_async_db)
):
    """
    ASYNC version: Decodes JWT and returns the current ADMIN User object.
    Use this for async routes that use get_async_db.
    """
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate admin credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    
    try:
        payload = jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
        user_id: int = payload.get("user_id")
        token_type: str = payload.get("type", "client")
        
        if user_id is None or token_type != "admin":
            raise credentials_exception
            
    except JWTError:
        raise credentials_exception
        
    # Lazy import to avoid circular dependency
    from models.admin import AdminUser 
    
    # Use async query with select()
    result = await db.execute(select(AdminUser).where(AdminUser.id == user_id))
    admin = result.scalars().first()
    
    if admin is None:
        raise credentials_exception
        
    return admin


# ==============================================================================
# --- PARTNER AUTHENTICATION ---
# ==============================================================================

def get_current_partner(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db)
):
    """
    Decodes JWT and returns the current PARTNER User object.
    Checks `partners` table. Token must have type='partner'.
    """
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate partner credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    
    try:
        payload = jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
        user_id: int = payload.get("user_id")
        token_type: str = payload.get("type", "client")
        
        if user_id is None or token_type != "partner":
            raise credentials_exception
            
    except JWTError:
        raise credentials_exception
    
    from models.partner import Partner
    
    partner = db.query(Partner).filter(Partner.id == user_id).first()
    if partner is None or not partner.is_active:
        raise credentials_exception
        
    return partner


async def get_current_partner_async(
    token: str = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_async_db)
):
    """
    ASYNC version: Decodes JWT and returns the current PARTNER User object.
    """
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate partner credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    
    try:
        payload = jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
        user_id: int = payload.get("user_id")
        token_type: str = payload.get("type", "client")
        
        if user_id is None or token_type != "partner":
            raise credentials_exception
            
    except JWTError:
        raise credentials_exception
    
    from models.partner import Partner
    
    result = await db.execute(select(Partner).where(Partner.id == user_id))
    partner = result.scalars().first()
    
    if partner is None or not partner.is_active:
        raise credentials_exception
        
    return partner


# ==============================================================================
# --- GOOGLE OAUTH (with Channel Partner Attribution) ---
# ==============================================================================

def handle_google_oauth(code: str, db: Session, referral_code: str = None, utm_data: dict = None, partner_code: str = None):
    """
    Handles the entire Google OAuth2 callback flow.
    Now supports channel partner attribution via partner_code parameter.
    """
    # Step 1: Exchange code for token
    token_resp = requests.post("https://oauth2.googleapis.com/token", data={
        "code": code,
        "client_id": settings.GOOGLE_CLIENT_ID,
        "client_secret": settings.GOOGLE_CLIENT_SECRET,
        "redirect_uri": settings.GOOGLE_REDIRECT_URI,
        "grant_type": "authorization_code"
    }).json()

    access_token = token_resp.get("access_token")
    if not access_token:
        raise Exception("Google token exchange failed")

    # Step 2: Fetch user info
    user_info = requests.get(
        "https://www.googleapis.com/oauth2/v2/userinfo",
        headers={"Authorization": f"Bearer {access_token}"}
    ).json()

    email = user_info.get("email")
    if not email:
        raise Exception("Email missing in Google response")

    # Step 3: Check if user exists or create a new one
    user = db.query(User).filter(User.email == email).first()

    if not user:
        # --- CALCULATE TRIAL DATES ---
        now = datetime.utcnow()
        trial_end_date = now + timedelta(days=7)
        
        # Ensure utm_data is a dict
        utm = utm_data or {}

        # --- Resolve Channel Partner ---
        resolved_partner_id = None
        
        # Fallback to cookie if frontend forgot to pass the query parameter to the Google Login button
        final_partner_code = partner_code or utm.get("partner")
        
        if final_partner_code:
            from models.partner import Partner, PartnerStatus
            partner = db.query(Partner).filter(
                Partner.referral_code == final_partner_code,
                Partner.is_active == True,
                Partner.status == PartnerStatus.ACTIVE
            ).first()
            if partner:
                resolved_partner_id = partner.id

        # --- CREATE USER WITH TRIAL & UTM ---
        user = User(
            email=email,
            full_name=user_info.get("name"),
            image=user_info.get("picture"),
            oauth_provider="google",
            is_verified=True, 
            is_active=True,
            
            # Referral
            referred_by=referral_code if referral_code else utm.get("ref"),
            
            # Channel Partner Attribution
            partner_id=resolved_partner_id,
            
            # Trial Logic
            is_trial=True,
            trial_start=now,
            trial_end=trial_end_date,
            
            # UTM Attribution
            utm_source=utm.get("utm_source"),
            utm_medium=utm.get("utm_medium"),
            utm_campaign=utm.get("utm_campaign"),
            utm_content=utm.get("utm_content"),
            utm_term=utm.get("utm_term"),
            
            # Save First Touch Data
            first_touch=utm
        )
        db.add(user)
        db.flush() # Flush to generate user.id before granting credits

        # --- 🟢 GRANT CREDITS & REWARDS ---
        credit_service.assign_referral_code(db, user)
        
        # USE TRIAL CREDITS (50) INSTEAD OF STANDARD SIGNUP BONUS (2)
        try:
            credit_service.apply_trial_credits(db, user, amount=20)
        except Exception as e:
            print(f"⚠️ Failed to grant trial credits: {e}")

        # Apply Referral Bonus (if applicable)
        if referral_code:
            credit_service.apply_referral_rewards(db, user, referral_code)
        
        db.commit()
        db.refresh(user)
    else:
        # Existing user: update profile details
        user.full_name = user_info.get("name")
        user.image = user_info.get("picture")
        db.commit()

    return create_access_token(user.id)


def _exchange_for_long_lived_token(short_lived_token: str) -> dict:
    """
    Exchange a short-lived Meta token (~1-2 hours) for a long-lived token (~60 days).
    
    Meta API Docs: https://developers.facebook.com/docs/facebook-login/guides/access-tokens/get-long-lived/
    
    Returns:
        {"access_token": "...", "expires_in": 5184000}  (60 days in seconds)
    """
    response = requests.get(
        "https://graph.facebook.com/v22.0/oauth/access_token",
        params={
            "grant_type": "fb_exchange_token",
            "client_id": settings.META_CLIENT_ID,
            "client_secret": settings.META_CLIENT_SECRET,
            "fb_exchange_token": short_lived_token,
        }
    ).json()

    if response.get("access_token"):
        print(f"✅ [META TOKEN] Successfully exchanged for long-lived token (expires_in={response.get('expires_in', 'unknown')}s)")
        return response
    else:
        print(f"⚠️ [META TOKEN] Long-lived exchange failed: {response}. Falling back to short-lived token.")
        return {"access_token": short_lived_token, "expires_in": 3600}


def handle_meta_oauth(code: str, user_id: int, db: Session, fetch_ad_accounts: bool = True):
    # Step 1: Exchange Code for Short-Lived Access Token
    token_url = "https://graph.facebook.com/v22.0/oauth/access_token"
    params = {
        "client_id": settings.META_CLIENT_ID,
        "client_secret": settings.META_CLIENT_SECRET,
        "redirect_uri": settings.META_REDIRECT_URI,
        "code": code
    }
    token_response = requests.get(token_url, params=params).json()

    short_lived_token = token_response.get("access_token")
    if not short_lived_token:
        raise Exception("Failed to get Meta access token")

    # Step 1.5: Exchange short-lived token for long-lived token (~60 days)
    long_lived_response = _exchange_for_long_lived_token(short_lived_token)
    access_token = long_lived_response.get("access_token", short_lived_token)
    expires_in = long_lived_response.get("expires_in", 3600)

    # Step 2: Fetch FB User Info
    user_info = requests.get(
        "https://graph.facebook.com/v22.0/me",
        params={"access_token": access_token, "fields": "id,name,email"}
    ).json()

    fb_user_id = user_info.get("id")
    if not fb_user_id:
        raise Exception("Meta user ID not found")

    # Step 3: Check if THIS Facebook account is already linked to ANY user.
    # We query only by fb_user_id because it has a unique constraint.
    oauth = db.query(MetaOAuthAccount).filter_by(fb_user_id=fb_user_id).first()
    
    expiry = datetime.utcnow() + timedelta(seconds=expires_in)

    if oauth:
        # Re-assign to the current user (if they created a new SpotNXT account)
        oauth.user_id = user_id
        oauth.access_token = access_token
        oauth.token_expires_at = expiry
    else:
        oauth = MetaOAuthAccount(
            user_id=user_id,
            fb_user_id=fb_user_id,
            access_token=access_token,
            token_expires_at=expiry
        )
        db.add(oauth)

    db.flush()

    # Step 4: Optional - Fetch Ad Accounts (using long-lived token)
    if fetch_ad_accounts:
        ad_accounts_url = f"https://graph.facebook.com/v22.0/{fb_user_id}/adaccounts"
        ad_params = {
            "access_token": access_token,
            "fields": "id,name,currency,timezone_name"
        }
        ad_accounts_response = requests.get(ad_accounts_url, params=ad_params).json()

        for ad in ad_accounts_response.get("data", []):
            fb_account_id = ad.get("id")
            existing_ad = db.query(MetaAdAccount).filter_by(fb_account_id=fb_account_id).first()

            if existing_ad:
                existing_ad.name = ad.get("name")
                existing_ad.currency = ad.get("currency")
                existing_ad.timezone = ad.get("timezone_name")
                existing_ad.access_token = access_token
                existing_ad.user_id = user_id 
            else:
                new_ad = MetaAdAccount(
                    user_id=user_id,
                    fb_account_id=fb_account_id,
                    name=ad.get("name"),
                    currency=ad.get("currency"),
                    timezone=ad.get("timezone_name"),
                    access_token=access_token
                )
                db.add(new_ad)

    db.commit()


async def sync_pixels_for_user(user_id: int):
    """
    Background task to fetch and save the Pixel ID for all ad accounts linked to a user.
    """
    from db.session import AsyncSessionLocal
    from services.meta.meta_api import MetaAdsService
    from models.meta.ad_accounts import MetaAdAccount
    from sqlalchemy import select
    
    async with AsyncSessionLocal() as db:
        result = await db.execute(select(MetaAdAccount).where(MetaAdAccount.user_id == user_id))
        accounts = result.scalars().all()
        
        meta_service = MetaAdsService()
        for account in accounts:
            if account.access_token and account.fb_account_id:
                fb_id = account.fb_account_id.replace("act_", "")
                try:
                    pixels = await meta_service.get_ad_account_pixels(fb_id, account.access_token)
                    if pixels:
                        # Grab the first active pixel if possible
                        active_pixels = [p for p in pixels if not p.get('is_unavailable')]
                        chosen_pixel = active_pixels[0] if active_pixels else pixels[0]
                        account.pixel_id = chosen_pixel.get("id")
                        print(f"✅ [SYNC] Saved Pixel ID {account.pixel_id} for Ad Account {fb_id}")
                except Exception as e:
                    print(f"⚠️ [SYNC] Failed to sync pixel for Ad Account {fb_id}: {e}")
        
        await db.commit()