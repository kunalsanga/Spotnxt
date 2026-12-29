# models/google/__init__.py
"""
Google Ads database models package.

Exports all Google-specific models for ORM registration and Alembic migrations.
"""

from models.google.google_ad_account import GoogleAdAccount
from models.google.google_campaign import GoogleCampaign
from models.google.google_ad_group import GoogleAdGroup
from models.google.google_ads import GoogleAd
from models.google.google_campaign_daily import GoogleCampaignDaily

__all__ = [
    "GoogleAdAccount",
    "GoogleCampaign",
    "GoogleAdGroup",
    "GoogleAd",
    "GoogleCampaignDaily",
]
