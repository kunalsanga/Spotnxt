import os
import json
from datetime import timedelta, datetime
from typing import Optional
from urllib.parse import urlencode

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status, Request
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from fastapi.responses import RedirectResponse
from jose import JWTError, jwt
from sqlalchemy.orm import Session

# --- 1. LOCAL IMPORTS ---
from db.session import get_db
from models.user import User
from config import settings
from services.auth import handle_google_oauth, handle_meta_oauth, create_access_token
from services.meta.campaign_data import run_fast_sync_all_user_accounts, run_background_sync
from services.email import send_otp_email  # <--- Ensure you created this file
from utils.security import get_password_hash, verify_password, generate_otp
from services.subscription.credit import credit_service
# -------------------------------

# --- 2. SCHEMAS (Updated for Smart Flow) ---
from schemas.auth import (
    EmailRequest, 
    SignupComplete, 
    UserLogin, 
    UserSignup,
    TokenResponse, 
    ForgotPasswordRequest,
    UserResponse,
    TestLoginRequest
)

router = APIRouter()

# ==============================================================================
# A. CORE DEPENDENCIES (Security & User Fetching)
# ==============================================================================

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/token")


def get_current_user(
    db: Session = Depends(get_db), token: str = Depends(oauth2_scheme)
) -> User:
    """Decodes JWT and returns the current CLIENT User object."""
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    
    if not settings.JWT_SECRET:
        raise RuntimeError("JWT_SECRET environment variable is not set.")

    try:
        payload = jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
        user_id: Optional[int] = payload.get("user_id")
        token_type: str = payload.get("type", "client")
        
        if user_id is None or token_type != "client":
             # If it's an admin token, don't return a Client User
            if token_type == "admin":
                 # This function specifically requests a CLIENT user. Admin tokens not accepted here.
                 # Unless we want unified access? Requirement says "Isolated Citadel".
                 # So we reject admin tokens for client routes.
                raise credentials_exception
            raise credentials_exception
            
    except JWTError:
        raise credentials_exception
    
    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        raise credentials_exception
    
    return user


# ==============================================================================
# B. CORE AUTH FLOW (Signup, Signin, Me, ForgotPassword)
# ==============================================================================

# --- STEP 1: IDENTIFY USER ---
@router.post("/auth/identify-user", status_code=200, tags=["Authentication"])
def identify_user(payload: EmailRequest, db: Session = Depends(get_db)):
    """
    Checks if email exists.
    - If YES (Verified): Return {exists: true}. Frontend -> Show Password.
    - If NO (or Unverified): Send OTP. Return {exists: false}. Frontend -> Show Signup.
    """
    user = db.query(User).filter(User.email == payload.email).first()

    # SCENARIO A: Existing, Verified User -> Go to Password Login
    if user and user.is_verified:
        return {
            "exists": True, 
            "message": "User exists. Please enter password."
        }

    # SCENARIO B: New User OR Unverified User -> Send OTP
    otp = generate_otp()
    otp_expiry = datetime.utcnow() + timedelta(minutes=10)

    if not user:
        # Create a "Stub" user (Inactive, No Password yet)
        new_user = User(
            email=payload.email,
            is_verified=False,
            is_active=False,
            otp_code=otp,
            otp_expires_at=otp_expiry,
            oauth_provider="email"
        )
        db.add(new_user)
        db.commit()
        # Log for debugging
        print(f"📧 [NEW USER] OTP for {payload.email}: {otp}")
        
    else:
        # User exists but failed previous verification -> Resend OTP
        user.otp_code = otp
        user.otp_expires_at = otp_expiry
        db.commit()
        print(f"📧 [RESEND] OTP for {payload.email}: {otp}")

    # Send Email (Real or Console Log)
    send_otp_email(payload.email, otp)

    return {
        "exists": False, 
        "message": "User not found or unverified. OTP sent to email."
    }


# --- STEP 2 (Option A): COMPLETE SIGNUP (Verify OTP + Set Password) ---
@router.post("/auth/signup/complete", response_model=TokenResponse, tags=["Authentication"])
def complete_signup(payload: SignupComplete, db: Session = Depends(get_db)):
    """
    Finalizes signup: Verifies OTP, Sets Password, Activates Account.
    Flow: User enters Email -> Sets Password (Frontend) -> Receives OTP -> Submits all here.
    """
    
    # 1. Manual Password Validation (Double check)
    if len(payload.password) < 12:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, 
            detail="Password must be at least 12 characters long."
        )

    # 2. Find User
    user = db.query(User).filter(User.email == payload.email).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, 
            detail="User not found. Please restart the signup process."
        )

    # 3. Verify OTP
    if not user.otp_code:
        raise HTTPException(status_code=400, detail="No OTP request found. Please request a new code.")

    if user.otp_code != payload.otp_code:
        raise HTTPException(status_code=400, detail="Invalid verification code.")
    
    if user.otp_expires_at < datetime.utcnow():
        raise HTTPException(status_code=400, detail="Verification code expired. Please request a new one.")

    # 4. Success: Set Password & Activate
    user.hashed_password = get_password_hash(payload.password)
    
    # Optional: Set a default name from email (e.g., "akashsekar6624") if you want
    if not user.full_name:
        user.full_name = payload.email.split("@")[0]

    user.is_verified = True
    user.is_active = True
    user.otp_code = None       # Clear the OTP used
    user.otp_expires_at = None 
    
    db.commit()
    db.refresh(user)

    # 5. Generate Token & Auto-Login
    access_token = create_access_token(user_id=user.id)
    
    return {
        "access_token": access_token, 
        "token_type": "bearer",
        "user_status": "active"
    }



# --- STEP 2 (Option B): LOGIN (Standard Password) ---
# api/routes/auth.py

@router.post("/auth/login", response_model=TokenResponse, tags=["Authentication"])
def login(
    payload: UserLogin, 
    background_tasks: BackgroundTasks, 
    db: Session = Depends(get_db)
):
    """
    Standard password-based login for verified users.
    Supports multiple modes:
    - Password login: provide email + password
    - OTP login: provide email + otp_code
    - Request OTP: set request_otp=True to receive OTP via email
    """
    user = db.query(User).filter(User.email == payload.email).first()
    
    # Mode 1: Request OTP for passwordless login
    if payload.request_otp:
        if user:
            otp = generate_otp()
            user.otp_code = otp
            user.otp_expires_at = datetime.utcnow() + timedelta(minutes=15)
            db.commit()
            background_tasks.add_task(send_otp_email, user.email, otp)
        # Always return success to prevent user enumeration
        return {"access_token": "", "token_type": "bearer", "message": "If an account exists, an OTP has been sent."}
    
    # User must exist for password/OTP login
    if not user:
        raise HTTPException(status_code=401, detail="Invalid credentials")
    
    if not user.is_verified:
        raise HTTPException(status_code=403, detail="Account not verified. Please complete signup.")
    
    # Mode 2: OTP-based login
    if payload.otp_code:
        if not user.otp_code or user.otp_code != payload.otp_code:
            raise HTTPException(status_code=401, detail="Invalid or expired OTP")
        if user.otp_expires_at and user.otp_expires_at < datetime.utcnow():
            raise HTTPException(status_code=401, detail="OTP has expired. Please request a new one.")
        # Clear OTP after successful use
        user.otp_code = None
        user.otp_expires_at = None
        db.commit()
        access_token = create_access_token(user_id=user.id)
        return {"access_token": access_token, "token_type": "bearer", "user_status": "existing"}
    
    # Mode 3: Password-based login
    if payload.password:
        if not user.hashed_password or not verify_password(payload.password, user.hashed_password):
            raise HTTPException(status_code=401, detail="Invalid credentials")
        access_token = create_access_token(user_id=user.id)
        return {"access_token": access_token, "token_type": "bearer", "user_status": "existing"}
    
    # No valid authentication method provided
    raise HTTPException(status_code=400, detail="Please provide password or OTP for login")


@router.get("/auth/me", response_model=UserResponse)
def get_current_user_profile(current_user: User = Depends(get_current_user)):
    """
    1.4 Get Current User
    """
    return UserResponse(
        id=current_user.id,
        name=current_user.full_name,
        email=current_user.email,
        role="Admin" if current_user.is_admin else "User",
        avatar=current_user.image,
        workspaceName=current_user.workspace_name
    )


@router.post("/auth/resend-otp", tags=["Authentication"])
def resend_otp(
    payload: EmailRequest, 
    background_tasks: BackgroundTasks, 
    db: Session = Depends(get_db)
):
    """
    Regenerates a new OTP and sends it to the user.
    Works for both Signup (unverified) and Login (verified) users.
    """
    user = db.query(User).filter(User.email == payload.email).first()

    if not user:
        # Security: Don't reveal if user exists. 
        # Pretend we sent it to avoid "User Enumeration" attacks.
        return {"message": "If this email exists, a new code has been sent."}

    # 1. Generate New Code
    new_otp = generate_otp()
    user.otp_code = new_otp
    user.otp_expires_at = datetime.utcnow() + timedelta(minutes=10)
    
    db.commit()

    # 2. Send Email (Background Task)
    background_tasks.add_task(send_otp_email, user.email, new_otp)

    return {"message": "New verification code sent."}

# --- SWAGGER UI LOGIN HELPER ---
@router.post("/auth/token", response_model=TokenResponse, tags=["Authentication"])
async def login_for_access_token(
    db: Session = Depends(get_db), form_data: OAuth2PasswordRequestForm = Depends()
):
    """
    Enables the 'Authorize' button in Swagger UI.
    """
    user = db.query(User).filter(User.email == form_data.username).first()
    
    if not user or not user.hashed_password or not verify_password(form_data.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    
    if not user.is_verified:
        raise HTTPException(status_code=403, detail="Account not verified.")
    
    access_token = create_access_token(user_id=user.id)
    return {"access_token": access_token, "token_type": "bearer", "user_status": "existing"}


# ==============================================================================
# ROUTE ALIASES (for frontend compatibility)
# ==============================================================================

@router.post("/auth/signin", response_model=TokenResponse, tags=["Authentication"])
def signin_alias(
    payload: UserLogin, 
    background_tasks: BackgroundTasks, 
    db: Session = Depends(get_db)
):
    """Alias for /auth/login - supports frontend naming convention."""
    return login(payload, background_tasks, db)


@router.post("/auth/signup", response_model=TokenResponse, tags=["Authentication"])
def signup_alias(payload: SignupComplete, db: Session = Depends(get_db)):
    """Alias for /auth/signup/complete - supports frontend naming convention."""
    return complete_signup(payload, db)


@router.post("/auth/forgot-password", tags=["Authentication"])
def forgot_password(
    payload: EmailRequest, 
    background_tasks: BackgroundTasks, 
    db: Session = Depends(get_db)
):
    """
    Send OTP for password reset flow.
    User enters email -> receives OTP -> uses OTP to login or reset.
    """
    user = db.query(User).filter(User.email == payload.email).first()
    
    if user:
        otp = generate_otp()
        user.otp_code = otp
        user.otp_expires_at = datetime.utcnow() + timedelta(minutes=15)
        db.commit()
        background_tasks.add_task(send_otp_email, user.email, otp)
    
    # Always return success to prevent user enumeration
    return {"message": "If an account exists with this email, a reset code has been sent."}


# ==============================================================================
# C. OAUTH FLOWS (Google & Meta)
# ==============================================================================

@router.get("/auth/google/login", tags=["Authentication"])
def google_login(request: Request):
    ref_code = request.query_params.get("ref")
    partner_code = request.query_params.get("partner")
    
    # Build state with both referral and partner codes
    state_parts = []
    if ref_code:
        state_parts.append(f"ref:{ref_code}")
    if partner_code:
        state_parts.append(f"partner:{partner_code}")
    state = "|".join(state_parts) if state_parts else "no-ref"

    params = {
        "client_id": settings.GOOGLE_CLIENT_ID,
        "redirect_uri": settings.GOOGLE_REDIRECT_URI,
        "response_type": "code",
        "scope": "openid email profile",
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    }
    google_auth_url = f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(params)}"
    return RedirectResponse(google_auth_url)


@router.get("/auth/google/callback", tags=["Authentication"])
async def google_callback(request: Request, db: Session = Depends(get_db)):
    code = request.query_params.get("code")
    state = request.query_params.get("state")
    if not code:
        raise HTTPException(status_code=400, detail="Missing authorization code")

    # Parse state for referral and partner codes
    referral_code = None
    partner_code = None
    if state:
        for part in state.split("|"):
            if part.startswith("ref:"):
                referral_code = part.split("ref:", 1)[1]
            elif part.startswith("partner:"):
                partner_code = part.split("partner:", 1)[1]

    utm_cookie = request.cookies.get("utm_data")
    utm = json.loads(utm_cookie) if utm_cookie else {}
    try:
        # Pass partner_code for channel partner attribution
        jwt_token = handle_google_oauth(
            code, db, referral_code, utm_data=utm, partner_code=partner_code
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    redirect_url = f"{settings.FRONTEND_URL}/connect-meta?token={jwt_token}"
    return RedirectResponse(url=redirect_url)


@router.get("/auth/partner/refer", tags=["Authentication"])
def partner_refer(code: str, request: Request, db: Session = Depends(get_db)):
    """
    Sets a cookie with the partner's referral code and redirects to the frontend sign-in page.
    This bypasses the issue of the frontend not forwarding the partner query parameter.
    """
    if not code:
        raise HTTPException(status_code=400, detail="Missing partner referral code")
    
    # Verify if the partner is valid and active
    from models.partner import Partner, PartnerStatus
    partner = db.query(Partner).filter(
        Partner.referral_code == code,
        Partner.is_active == True,
        Partner.status == PartnerStatus.ACTIVE
    ).first()
    
    redirect_url = f"{settings.FRONTEND_URL}/sign-in"
    response = RedirectResponse(url=redirect_url)
    
    if partner:
        # Load existing UTM cookie to merge
        utm_cookie = request.cookies.get("utm_data")
        utm_data = {}
        if utm_cookie:
            try:
                utm_data = json.loads(utm_cookie)
                if not isinstance(utm_data, dict):
                    utm_data = {}
            except Exception:
                utm_data = {}
                
        utm_data["partner"] = code
        cookie_value = json.dumps(utm_data)
        
        # Determine cookie domain for cross-subdomain support in production/UAT
        cookie_domain = None
        if settings.ENV != "local":
            cookie_domain = "spotnxt.com"
            
        response.set_cookie(
            key="utm_data",
            value=cookie_value,
            max_age=7 * 24 * 60 * 60, # 7 days
            path="/",
            domain=cookie_domain,
            httponly=True,
            secure=settings.ENV != "local",
            samesite="lax"
        )
    return response


@router.get("/auth/meta/login", tags=["Authentication"])
def meta_login(current_user: User = Depends(get_current_user)): 
    user_id = current_user.id
    state_payload = {
        "user_id": user_id,
        "exp": datetime.utcnow() + timedelta(minutes=10)
    }
    state_token = jwt.encode(state_payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)

    required_scope = ",".join([
        "public_profile", "email", "ads_read", "ads_management", 
        "business_management", "pages_show_list", "pages_read_engagement"
    ])

    params = {
        "client_id": settings.META_CLIENT_ID,
        "redirect_uri": settings.META_REDIRECT_URI,
        "response_type": "code",
        "scope": required_scope,
        "state": state_token
    }
    auth_url = f"https://www.facebook.com/v22.0/dialog/oauth?{urlencode(params)}"
    
    return {"redirect_url": auth_url}


@router.get("/auth/meta/callback", tags=["Authentication"])
async def meta_callback(
    request: Request,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db)
):
    code = request.query_params.get("code")
    state = request.query_params.get("state")

    if not code or not state:
        raise HTTPException(status_code=400, detail="Missing code or state")

    try:
        payload = jwt.decode(state, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
        user_id = payload.get("user_id")
        if not user_id:
            raise HTTPException(status_code=400, detail="Invalid token inside state")
    except JWTError as e:
        raise HTTPException(status_code=403, detail=f"Invalid state token: {str(e)}")

    try:
        handle_meta_oauth(code=code, user_id=user_id, db=db)

        # ✅ FAST SYNC: Fetch all campaign names for all accounts in 1 batch HTTP call (~3 sec)
        # Runs BEFORE the user lands on the /agent page so campaigns are already there.
        background_tasks.add_task(run_fast_sync_all_user_accounts, user_id)

        # ✅ FULL SYNC: Fetch insights/breakdowns/ad-sets (runs quietly, ~1-2 min)
        # Fills in metrics (spend, clicks, ROAS) progressively after the user is already viewing.
        from models.meta.ad_accounts import MetaAdAccount as _MetaAdAccount
        from services.auth import sync_pixels_for_user # <--- Imported pixel sync

        ad_accounts = db.query(_MetaAdAccount).filter_by(user_id=user_id).all()
        for account in ad_accounts:
            background_tasks.add_task(run_background_sync, account.id)

        # ✅ PIXEL SYNC: Fetch and save Pixel IDs for the ad accounts
        background_tasks.add_task(sync_pixels_for_user, user_id)

        return RedirectResponse(url=f"{settings.FRONTEND_URL}/agent")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Meta OAuth failed: {str(e)}")


# ==============================================================================
# D. META TOKEN MANAGEMENT
# ==============================================================================

@router.get("/auth/meta/token-status", tags=["Authentication"])
def meta_token_status(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Check the health of the user's stored Meta access token.
    
    Returns:
        - status: "valid" | "expiring_soon" | "expired" | "not_connected"
        - expires_at: ISO timestamp of when the token expires
        - days_remaining: number of days until expiry
        - action_required: whether the user needs to reconnect
    """
    from models.meta.ad_accounts import MetaOAuthAccount

    oauth = db.query(MetaOAuthAccount).filter_by(user_id=current_user.id).first()

    if not oauth:
        return {
            "status": "not_connected",
            "message": "No Meta account connected. Please connect your Meta account.",
            "action_required": True
        }

    now = datetime.utcnow()
    expires_at = oauth.token_expires_at

    if not expires_at or expires_at < now:
        return {
            "status": "expired",
            "expires_at": str(expires_at) if expires_at else None,
            "days_remaining": 0,
            "message": "Your Meta connection has expired. Please reconnect.",
            "action_required": True
        }

    days_remaining = (expires_at - now).days

    if days_remaining <= 7:
        return {
            "status": "expiring_soon",
            "expires_at": str(expires_at),
            "days_remaining": days_remaining,
            "message": f"Your Meta connection expires in {days_remaining} days. Please reconnect to avoid interruption.",
            "action_required": True
        }

    return {
        "status": "valid",
        "expires_at": str(expires_at),
        "days_remaining": days_remaining,
        "message": f"Your Meta connection is active for {days_remaining} more days.",
        "action_required": False
    }


@router.get("/auth/meta/reauthorize", tags=["Authentication"])
def meta_reauthorize(current_user: User = Depends(get_current_user)):
    """
    Generate a re-authorization URL for when the user's Meta token has expired
    or permissions are missing. Uses auth_type=rerequest so Facebook only asks
    for the permissions that are missing, not all of them again.
    """
    user_id = current_user.id
    state_payload = {
        "user_id": user_id,
        "exp": datetime.utcnow() + timedelta(minutes=10)
    }
    state_token = jwt.encode(state_payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)

    required_scope = ",".join([
        "public_profile", "email", "ads_read", "ads_management",
        "business_management", "pages_show_list", "pages_read_engagement"
    ])

    params = {
        "client_id": settings.META_CLIENT_ID,
        "redirect_uri": settings.META_REDIRECT_URI,
        "response_type": "code",
        "scope": required_scope,
        "state": state_token,
        "auth_type": "rerequest",   # Only re-ask for declined/missing permissions
    }
    auth_url = f"https://www.facebook.com/v22.0/dialog/oauth?{urlencode(params)}"

    return {"redirect_url": auth_url, "reason": "Token expired or permissions missing. Redirect user to this URL."}

