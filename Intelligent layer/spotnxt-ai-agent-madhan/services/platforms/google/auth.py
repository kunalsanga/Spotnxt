# services/platforms/google/auth.py
"""
Google Ads Authentication Helpers (Scenario C)

Handles OAuth2 token refresh for Google Ads API access.
The initial OAuth flow is handled by services/google/google_auth.py.
This module handles ongoing token management (refresh tokens → access tokens).
"""

import logging
import requests
from typing import Optional
from config import settings

log = logging.getLogger("google_ads_auth")


def refresh_access_token(refresh_token: str) -> str:
    """
    Exchange a refresh_token for a fresh access_token.
    
    Google OAuth tokens expire after 1 hour. This function uses the stored
    refresh_token to get a new short-lived access_token for API calls.
    
    Args:
        refresh_token: The long-lived refresh token stored in GoogleAdAccount
        
    Returns:
        A fresh access_token string
        
    Raises:
        Exception: If token refresh fails
    """
    response = requests.post("https://oauth2.googleapis.com/token", data={
        "client_id": settings.GOOGLE_CLIENT_ID,
        "client_secret": settings.GOOGLE_CLIENT_SECRET,
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
    })
    
    data = response.json()
    
    access_token = data.get("access_token")
    if not access_token:
        error = data.get("error", "unknown")
        error_desc = data.get("error_description", "")
        log.error(f"[GOOGLE AUTH] Token refresh failed: {error} - {error_desc}")
        raise Exception(f"Google token refresh failed: {error} - {error_desc}")
    
    log.info(f"[GOOGLE AUTH] Successfully refreshed access token (expires_in={data.get('expires_in', '?')}s)")
    return access_token


def get_access_token_from_code(code: str, redirect_uri: str) -> dict:
    """
    Exchange an OAuth authorization code for tokens.
    Used during the initial OAuth callback flow.
    
    Returns:
        {"access_token": "...", "refresh_token": "...", "expires_in": 3600}
    """
    response = requests.post("https://oauth2.googleapis.com/token", data={
        "code": code,
        "client_id": settings.GOOGLE_CLIENT_ID,
        "client_secret": settings.GOOGLE_CLIENT_SECRET,
        "redirect_uri": redirect_uri,
        "grant_type": "authorization_code",
    })
    
    data = response.json()
    
    if not data.get("access_token"):
        log.error(f"[GOOGLE AUTH] Code exchange failed: {data}")
        raise Exception(f"Google token exchange failed: {data}")
    
    return data


def validate_developer_token(developer_token: str, access_token: str) -> bool:
    """
    Validate that a developer token is working by making a lightweight API call.
    
    Returns:
        True if the token is valid and allowed
    """
    from services.platforms.google.api import GOOGLE_ADS_API_BASE
    
    url = f"{GOOGLE_ADS_API_BASE}/customers:listAccessibleCustomers"
    headers = {
        "Authorization": f"Bearer {access_token}",
        "developer-token": developer_token,
    }
    
    try:
        response = requests.get(url, headers=headers, timeout=10)
        if response.status_code == 200:
            return True
        
        # Check for specific error
        if "DEVELOPER_TOKEN_PROHIBITED" in response.text:
            log.warning("[GOOGLE AUTH] Developer token is PROHIBITED for this project")
            return False
            
        return response.status_code == 200
    except Exception as e:
        log.error(f"[GOOGLE AUTH] Developer token validation failed: {e}")
        return False
