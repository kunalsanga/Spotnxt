# schemas/meta/budget.py

from pydantic import BaseModel, ConfigDict
from typing import List, Optional, Any


class AccountBudgetResponse(BaseModel):
    """Account-level budget and spend information."""
    account_name: str
    currency: str
    currency_offset: int = 100       # 100 for USD/INR, 1 for JPY, 1000 for BHD
    spend_cap: Optional[float] = None        # None = no cap set
    amount_spent: float = 0.0
    budget_remaining: Optional[float] = None  # None = unlimited
    balance: float = 0.0
    account_status: str = "Active"
    account_status_code: int = 1
    disable_reason: str = "None"
    funding_source_details: Optional[Any] = None

    model_config = ConfigDict(from_attributes=True)


class AdSetBudgetResponse(BaseModel):
    """Ad Set-level budget and spend information."""
    fb_adset_id: str
    name: str
    status: str
    daily_budget: Optional[float] = None
    lifetime_budget: Optional[float] = None
    budget_remaining: Optional[float] = None
    amount_spent: float = 0.0

    model_config = ConfigDict(from_attributes=True)


class CampaignBudgetResponse(BaseModel):
    """Campaign-level budget and spend information, including its ad sets."""
    fb_campaign_id: str
    name: str
    status: str
    daily_budget: Optional[float] = None
    lifetime_budget: Optional[float] = None
    budget_remaining: Optional[float] = None
    amount_spent: float = 0.0
    adsets: List[AdSetBudgetResponse] = []

    model_config = ConfigDict(from_attributes=True)


class BudgetAlertResponse(BaseModel):
    """A single alert about budget or payment issues."""
    alert_type: str       # "empty_budget" | "low_budget" | "payment_failure" | "account_disabled" | "campaign_budget_exhausted"
    severity: str         # "critical" | "warning" | "info"
    message: str

    model_config = ConfigDict(from_attributes=True)


class FullBudgetReportResponse(BaseModel):
    """Complete budget report for an ad account."""
    account: AccountBudgetResponse
    active_campaigns: List[CampaignBudgetResponse] = []
    all_campaigns: List[CampaignBudgetResponse] = []
    alerts: List[BudgetAlertResponse] = []

    model_config = ConfigDict(from_attributes=True)
