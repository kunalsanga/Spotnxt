# /schemas/ads.py

from pydantic import BaseModel, ConfigDict
from typing import List, Optional, Any
from datetime import datetime, date
from decimal import Decimal # Use Decimal for money
from fastapi import status

# --- Base schema for a single daily insight ---
class DailySummaryResponse(BaseModel):
    # This must match your CampaignDailySummary model
    date: date
    spend: Decimal
    impressions: Optional[int] = None
    clicks: Optional[int] = None
    reach: Optional[int] = None
    conversions: Optional[int] = None
    revenue: Optional[Decimal] = None
    ctr: Optional[float] = None
    cpc: Optional[Decimal] = None
    cpm: Optional[Decimal] = None
    cpa: Optional[Decimal] = None
    roas: Optional[float] = None
    frequency: Optional[float] = None
    
    # Updated to Pydantic v2 style to remove 'orm_mode' warning
    model_config = ConfigDict(from_attributes=True)


# --- Schema for Ad Set Daily Summary ---
class AdSetDailySummaryResponse(BaseModel):
    date: date
    spend: Decimal
    impressions: Optional[int] = None
    clicks: Optional[int] = None
    reach: Optional[int] = None
    conversions: Optional[int] = None
    revenue: Optional[Decimal] = None
    ctr: Optional[float] = None
    cpc: Optional[Decimal] = None
    cpm: Optional[Decimal] = None
    cpa: Optional[Decimal] = None
    roas: Optional[float] = None
    frequency: Optional[float] = None
    
    model_config = ConfigDict(from_attributes=True)


# --- Schema for Ad Daily Summary ---
class AdDailySummaryResponse(BaseModel):
    date: date
    spend: Decimal
    impressions: Optional[int] = None
    clicks: Optional[int] = None
    reach: Optional[int] = None
    conversions: Optional[int] = None
    revenue: Optional[Decimal] = None
    ctr: Optional[float] = None
    cpc: Optional[Decimal] = None
    cpm: Optional[Decimal] = None
    cpa: Optional[Decimal] = None
    roas: Optional[float] = None
    
    model_config = ConfigDict(from_attributes=True)


# --- This schema is used by your /api/meta/accounts endpoint ---
class AdAccountResponse(BaseModel):
    id: int
    fb_account_id: str
    name: str
    pixel_id: Optional[str] = None
    updated_at: Optional[datetime] = None

    # Updated to Pydantic v2 style
    model_config = ConfigDict(from_attributes=True)

# --- Response schema for individual ads ---
class AdResponse(BaseModel):
    id: int
    fb_ad_id: str
    name: str
    status: Optional[str] = None
    effective_status: Optional[str] = None
    preview_shareable_link: Optional[str] = None
    
    # Daily summaries for ad-level graphs
    daily_summaries: List[AdDailySummaryResponse] = []
    
    model_config = ConfigDict(from_attributes=True)


# --- Response schema for ad sets ---
class AdSetResponse(BaseModel):
    id: int
    fb_ad_set_id: str
    name: str
    status: Optional[str] = None
    budget_type: Optional[str] = None
    budget_value: Optional[float] = None
    
    # Nested ads
    ads: List[AdResponse] = []
    
    # Daily summaries for adset-level graphs
    daily_summaries: List[AdSetDailySummaryResponse] = []
    
    model_config = ConfigDict(from_attributes=True)


# --- This is the main response schema for campaigns ---
class CampaignResponseWithInsights(BaseModel):
    # Fields from MetaCampaign
    id: int
    fb_campaign_id: str
    name: str
    status: str
    objective: str
    
    # The field name here MUST match the relationship name in MetaCampaign
    daily_summaries: List[DailySummaryResponse] = []
    
    # Nested ad sets with ads
    ad_sets: List[AdSetResponse] = []

    # Updated to Pydantic v2 style
    model_config = ConfigDict(from_attributes=True)


# --- Facebook Page Schema (for Page resolution/dropdowns) ---
class FacebookPageInfo(BaseModel):
    id: str
    name: str
    picture: Optional[str] = None

class FacebookPagesResponse(BaseModel):
    pages: List[FacebookPageInfo]

