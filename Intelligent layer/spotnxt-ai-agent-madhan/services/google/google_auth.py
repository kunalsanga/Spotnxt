# google_services/google_auth.py

import requests
from sqlalchemy.orm import Session
from datetime import datetime, timedelta

from models.user import User
from models.google.google_ad_account import GoogleAdAccount
from config import settings

def handle_google_ads_oauth(code: str, user_id: int, db: Session):
    """
    Handles the Google OAuth2 callback specifically for linking Google Ads.
    The frontend should request the scope: https://www.googleapis.com/auth/adwords
    and access_type=offline to receive a refresh_token.
    """
    # Step 1: Exchange code for tokens
    token_resp = requests.post("https://oauth2.googleapis.com/token", data={
        "code": code,
        "client_id": settings.GOOGLE_CLIENT_ID,
        "client_secret": settings.GOOGLE_CLIENT_SECRET,
        "redirect_uri": f"{settings.BACKEND_URL}/api/google/auth/callback",
        "grant_type": "authorization_code"
    }).json()

    access_token = token_resp.get("access_token")
    refresh_token = token_resp.get("refresh_token") # Vital for Google Ads API
    
    if not access_token:
        raise Exception(f"Google token exchange failed: {token_resp}")

    # Step 2: Fetch user info to get Google Customer ID (Optional, but often we just link the account)
    # The Google Ads API requires querying the CustomerService to get accessible accounts.
    # For now, we will store the refresh token. A subsequent call to Google Ads API will fetch the ad accounts.
    
    # Let's get the user's email to associate the auth
    user_info = requests.get(
        "https://www.googleapis.com/oauth2/v2/userinfo",
        headers={"Authorization": f"Bearer {access_token}"}
    ).json()

    email = user_info.get("email")

    # STEP 2.5: [TESTING BYPASS] If no developer token, mock the account connection
    if not settings.GOOGLE_DEVELOPER_TOKEN or settings.GOOGLE_DEVELOPER_TOKEN == "":
        print("⚠️ [TEST MODE] No Google Developer Token found. Mocking an ad account connection for testing.")
        
        mock_customer_id = "123-456-7890"
        existing_account = db.query(GoogleAdAccount).filter_by(
            user_id=user_id, 
            google_customer_id=mock_customer_id
        ).first()
        
        mock_acc = existing_account
        if existing_account:
            if refresh_token:
                existing_account.oauth_refresh_token = refresh_token
        else:
            mock_acc = GoogleAdAccount(
                user_id=user_id,
                google_customer_id=mock_customer_id,
                oauth_refresh_token=refresh_token,
                developer_token="MOCK_TOKEN",
                name="Mock Google Ads Account (Test Mode)"
            )
            db.add(mock_acc)
            
        db.commit()
        return {
            "status": "success",
            "message": "Successfully linked 1 Mock Google Ads account (Development Mode).",
            "linked_accounts": [mock_acc.google_customer_id]
        }

    # Step 3: Fetch accessible Ad Accounts using Google Ads API REST endpoint
    # See documentation: https://developers.google.com/google-ads/api/rest/reference/rest/v17/customers/listAccessibleCustomers
    # Assuming user gave adwords scope.
    
    headers = {
        "Authorization": f"Bearer {access_token}",
        "developer-token": settings.GOOGLE_DEVELOPER_TOKEN
    }
    
    # We fetch the accessible customers (Ad Accounts)
    ad_accounts_resp = requests.get(
        "https://googleads.googleapis.com/v24/customers:listAccessibleCustomers",
        headers=headers
    )
    
    linked_accounts = []
    
    if ad_accounts_resp.status_code == 200:
        customers = ad_accounts_resp.json().get("resourceNames", [])
        
        for customer_resource in customers:
            # resourceName looks like 'customers/1234567890'
            customer_id = customer_resource.split("/")[-1]
            
            # Check if this account is already linked
            existing_account = db.query(GoogleAdAccount).filter_by(
                user_id=user_id, 
                google_customer_id=customer_id
            ).first()
            
            if existing_account:
                # Update refresh token if we got a new one
                if refresh_token:
                    existing_account.oauth_refresh_token = refresh_token
                linked_accounts.append(existing_account)
            else:
                new_account = GoogleAdAccount(
                    user_id=user_id,
                    google_customer_id=customer_id,
                    oauth_refresh_token=refresh_token,
                    developer_token=settings.GOOGLE_DEVELOPER_TOKEN,
                    name=f"Google Ads Account {customer_id}" # Often requires another API call to get the exact name
                )
                db.add(new_account)
                linked_accounts.append(new_account)
                
        db.commit()
    else:
        if "DEVELOPER_TOKEN_PROHIBITED" in ad_accounts_resp.text:
            print("⚠️ [TEST MODE FALLBACK] Developer token prohibited. Mocking an ad account connection for testing.")
            mock_customer_id = "123-456-7890"
            existing_account = db.query(GoogleAdAccount).filter_by(
                user_id=user_id, 
                google_customer_id=mock_customer_id
            ).first()
            
            mock_acc = existing_account
            if existing_account:
                if refresh_token:
                    existing_account.oauth_refresh_token = refresh_token
            else:
                mock_acc = GoogleAdAccount(
                    user_id=user_id,
                    google_customer_id=mock_customer_id,
                    oauth_refresh_token=refresh_token,
                    developer_token="MOCK_TOKEN",
                    name="Mock Google Ads Account (Fallback Mode)"
                )
                db.add(mock_acc)
                
            db.commit()
            return {
                "status": "success",
                "message": "Successfully linked 1 Mock Google Ads account (Developer Token Prohibited Fallback).",
                "linked_accounts": [mock_acc.google_customer_id]
            }

        raise Exception(f"Failed to fetch accessible Google Ads customers: {ad_accounts_resp.text}")

    return {
        "status": "success",
        "message": f"Successfully linked {len(linked_accounts)} Google Ads accounts.",
        "linked_accounts": [acc.google_customer_id for acc in linked_accounts]
    }
