# google_api/routes/google_auth_routes.py

from datetime import datetime, timedelta
from urllib.parse import urlencode
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session
from jose import jwt, JWTError

from db.session import get_db
from models.user import User
from config import settings
from api.routes.auth import get_current_user
from services.google.google_auth import handle_google_ads_oauth

router = APIRouter(prefix="/api/google/auth", tags=["Google Ads Auth"])

@router.get("/login")
def google_ads_login(current_user: User = Depends(get_current_user)):
    """
    Redirects the user to the Google OAuth2 consent screen asking for 
    the AdWords scope to manage Google Ads campaigns.
    """
    user_id = current_user.id
    
    # Encode state just like Meta flow to securely pass the user ID
    state_payload = {
        "user_id": user_id,
        "exp": datetime.utcnow() + timedelta(minutes=10)
    }
    state_token = jwt.encode(state_payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)

    scopes = [
        "openid",
        "email",
        "profile",
        "https://www.googleapis.com/auth/adwords"
    ]
    scope_str = " ".join(scopes)
    
    params = {
        "client_id": settings.GOOGLE_CLIENT_ID,
        "redirect_uri": settings.GOOGLE_REDIRECT_URI, # Reusing the same callback URI, we need to handle it properly
        "response_type": "code",
        "scope": scope_str,
        "access_type": "offline",
        "prompt": "consent",
        "state": f"ads:{state_token}" # Prefix with ads: so the generic callback knows to route it here, or we use a separate callback endpoint. 
    }
    # Actually, it's better to use a dedicated callback for Ads to avoid polluting the main login.
    # Let's override the redirect URI for this specific flow. We need to add this to Google Cloud Console later.
    ads_redirect_uri = f"{settings.BACKEND_URL}/api/google/auth/callback"
    params["redirect_uri"] = ads_redirect_uri
    
    auth_url = f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(params)}"
    
    return {"redirect_url": auth_url}


@router.get("/callback")
def google_ads_callback(request: Request, db: Session = Depends(get_db)):
    """
    Handles the redirect back from Google OAuth consent screen for Google Ads.
    """
    code = request.query_params.get("code")
    state = request.query_params.get("state")
    
    if not code or not state:
        raise HTTPException(status_code=400, detail="Missing code or state")

    # The prefix logic if we passed 'ads:xxx'
    if state.startswith("ads:"):
        state = state.split("ads:")[1]

    try:
        payload = jwt.decode(state, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
        user_id = payload.get("user_id")
        if not user_id:
            raise HTTPException(status_code=400, detail="Invalid token inside state")
    except JWTError as e:
        raise HTTPException(status_code=403, detail=f"Invalid state token: {str(e)}")

    try:
        # Pass to the service handler
        result = handle_google_ads_oauth(code=code, user_id=user_id, db=db)
        
        # Redirect back to the frontend agent page
        return RedirectResponse(url=f"{settings.FRONTEND_URL}/agent?google_ads_linked=true")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Google Ads OAuth failed: {str(e)}")
