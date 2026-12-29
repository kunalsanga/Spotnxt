# services/platforms/google/auth.py
"""
Google Ads Authentication Service.

Handles:
- Building a GoogleAdsClient from stored credentials
- Refreshing OAuth2 access tokens using refresh tokens
- Fetching accessible customer IDs for a linked account

This works alongside the existing services/google/google_auth.py which
handles the initial OAuth2 login flow. This module handles the ongoing
API authentication after the user has already linked their account.
"""

import logging
from typing import Any, Dict, List, Optional

import requests
from google.ads.googleads.client import GoogleAdsClient
from google.ads.googleads.errors import GoogleAdsException

from config import settings

logger = logging.getLogger(__name__)

# Google Ads API version — update as needed
GOOGLE_ADS_API_VERSION = "v24"


def build_google_ads_client(
    refresh_token: str,
    customer_id: Optional[str] = None,
    login_customer_id: Optional[str] = None,
) -> GoogleAdsClient:
    """
    Build an authenticated GoogleAdsClient from stored credentials.
    
    Args:
        refresh_token: The user's OAuth2 refresh token (stored in DB)
        customer_id: The target Google Ads customer ID (optional, can be set per-request)
        login_customer_id: The MCC/manager account ID (if managing through an MCC)
    
    Returns:
        An authenticated GoogleAdsClient ready to make API calls
    """
    # Strip dashes from customer IDs — Google API wants digits only
    if customer_id:
        customer_id = customer_id.replace("-", "")
    if login_customer_id:
        login_customer_id = login_customer_id.replace("-", "")

    # Note: We DO NOT fallback to settings.GOOGLE_LOGIN_CUSTOMER_ID here automatically.
    # If the user's email has DIRECT access to the ad account, sending a Manager ID causes PERMISSION_DENIED.

    credentials = {
        "developer_token": settings.GOOGLE_DEVELOPER_TOKEN,
        "client_id": settings.GOOGLE_CLIENT_ID,
        "client_secret": settings.GOOGLE_CLIENT_SECRET,
        "refresh_token": refresh_token,
        "use_proto_plus": True,  # Use modern proto-plus message types
    }

    if login_customer_id:
        credentials["login_customer_id"] = login_customer_id

    try:
        client = GoogleAdsClient.load_from_dict(credentials, version=GOOGLE_ADS_API_VERSION)
        logger.info(f"✅ GoogleAdsClient built successfully (customer_id={customer_id})")
        return client
    except Exception as e:
        logger.error(f"❌ Failed to build GoogleAdsClient: {e}")
        raise


def refresh_access_token(refresh_token: str) -> str:
    """
    Use a refresh token to get a fresh access token.
    Useful for REST API calls that need a Bearer token.
    
    Returns:
        A fresh access_token string
    """
    resp = requests.post("https://oauth2.googleapis.com/token", data={
        "client_id": settings.GOOGLE_CLIENT_ID,
        "client_secret": settings.GOOGLE_CLIENT_SECRET,
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
    })
    
    data = resp.json()
    access_token = data.get("access_token")
    
    if not access_token:
        raise Exception(f"Failed to refresh Google access token: {data}")
    
    logger.info("✅ Google access token refreshed successfully")
    return access_token


def get_accessible_customers(refresh_token: str) -> List[str]:
    """
    Fetch all Google Ads customer IDs accessible to this user.
    Uses the REST API (no SDK needed) for simplicity.
    
    Returns:
        List of customer IDs (digits only, no dashes)
    """
    access_token = refresh_access_token(refresh_token)
    
    headers = {
        "Authorization": f"Bearer {access_token}",
        "developer-token": settings.GOOGLE_DEVELOPER_TOKEN,
    }
    
    resp = requests.get(
        f"https://googleads.googleapis.com/{GOOGLE_ADS_API_VERSION}/customers:listAccessibleCustomers",
        headers=headers,
    )
    
    if resp.status_code != 200:
        raise Exception(f"Failed to list accessible customers: {resp.text}")
    
    resource_names = resp.json().get("resourceNames", [])
    # resourceName format: "customers/1234567890"
    customer_ids = [name.split("/")[-1] for name in resource_names]
    
    logger.info(f"✅ Found {len(customer_ids)} accessible Google Ads customers")
    return customer_ids


def get_customer_name(client: GoogleAdsClient, customer_id: str) -> str:
    """
    Fetch the descriptive name of a Google Ads customer account.
    
    Args:
        client: An authenticated GoogleAdsClient
        customer_id: The customer ID (digits only)
        
    Returns:
        The account's descriptive name
    """
    customer_id = customer_id.replace("-", "")
    
    try:
        ga_service = client.get_service("GoogleAdsService")
        query = "SELECT customer.descriptive_name FROM customer LIMIT 1"
        
        response = ga_service.search(customer_id=customer_id, query=query)
        for row in response:
            return row.customer.descriptive_name
        
        return f"Google Ads Account {customer_id}"
    except GoogleAdsException as e:
        logger.warning(f"Could not fetch customer name for {customer_id}: {e}")
        return f"Google Ads Account {customer_id}"
