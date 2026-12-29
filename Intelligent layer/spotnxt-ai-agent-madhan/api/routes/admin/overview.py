from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from db.session import get_async_db
from services.auth import get_current_admin_user_async
from models.admin import AdminUser
from models.user import User
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime, timedelta

router = APIRouter(prefix="/admin/overview", tags=["Admin Overview"])

# --- Schemas ---
class DashboardMetrics(BaseModel):
    websiteVisits: int
    signupsCompleted: int
    activatedUsers: int
    trialToPaidPercent: str
    netRevenue: str
    changes: dict

class AcquisitionDataPoint(BaseModel):
    date: str
    value: int

class FunnelStage(BaseModel):
    name: str
    count: int
    percentage: float

class FunnelResponse(BaseModel):
    stages: List[FunnelStage]
    overallConversion: float

class ChannelEfficiency(BaseModel):
    channel: str
    visits: int
    signups: int
    conversionRate: float
    efficiency: str

class KPIMetrics(BaseModel):
    activationRate: float
    timeToFirstAudit: float
    paidConversionRate: float

# --- Routes ---

@router.get("/metrics", response_model=DashboardMetrics)
async def get_dashboard_metrics(
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Get high-level dashboard summary metrics.
    """
    result = await db.execute(select(func.count(User.id)))
    total_clients = result.scalar() or 0
    
    # Calculate activated users (users who have connected ad accounts - placeholder)
    activated = int(total_clients * 0.6)  # Placeholder: 60% activation rate
    
    return DashboardMetrics(
        websiteVisits=12480,  # Would come from analytics integration
        signupsCompleted=total_clients,
        activatedUsers=activated,
        trialToPaidPercent="14.2%",
        netRevenue="₹14.5L",
        changes={
            "visits": 12.5,
            "signups": 8.2,
            "activated": 15.3,
            "conversion": 2.1,
            "revenue": 18.7
        }
    )

@router.get("/acquisition-trend", response_model=List[AcquisitionDataPoint])
async def get_acquisition_trend(
    period: str = Query("daily", enum=["daily", "weekly", "monthly"]),
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Get daily/weekly/monthly acquisition trend data.
    """
    # Generate last 30 days of data
    data = []
    base_date = datetime.now()
    
    for i in range(30):
        date = base_date - timedelta(days=29-i)
        # Simulated data - would come from actual analytics
        import random
        value = random.randint(20, 50)
        data.append(AcquisitionDataPoint(
            date=date.strftime("%Y-%m-%d"),
            value=value
        ))
    
    return data

@router.get("/funnel", response_model=FunnelResponse)
async def get_activation_funnel(
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Get activation funnel with conversion stages.
    """
    result = await db.execute(select(func.count(User.id)))
    total_signups = result.scalar() or 842
    
    stages = [
        FunnelStage(name="SIGNUP", count=total_signups, percentage=100),
        FunnelStage(name="ONBOARDING", count=int(total_signups * 0.85), percentage=85),
        FunnelStage(name="CONNECT_AD_ACCOUNT", count=int(total_signups * 0.75), percentage=75),
        FunnelStage(name="AUDIT_COMPLETED", count=int(total_signups * 0.60), percentage=60),
        FunnelStage(name="UPGRADE_STARTED", count=int(total_signups * 0.30), percentage=30),
        FunnelStage(name="PAYMENT", count=int(total_signups * 0.20), percentage=20),
    ]
    
    return FunnelResponse(
        stages=stages,
        overallConversion=14.7
    )

@router.get("/channel-efficiency", response_model=List[ChannelEfficiency])
async def get_channel_efficiency(
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Get marketing channel efficiency scores.
    """
    channels = [
        ChannelEfficiency(channel="Google Ads", visits=4500, signups=320, conversionRate=7.1, efficiency="High"),
        ChannelEfficiency(channel="LinkedIn", visits=2100, signups=184, conversionRate=8.8, efficiency="High"),
        ChannelEfficiency(channel="Direct", visits=3200, signups=180, conversionRate=5.6, efficiency="Medium"),
        ChannelEfficiency(channel="Partner Referral", visits=1800, signups=158, conversionRate=8.8, efficiency="High"),
        ChannelEfficiency(channel="Organic Search", visits=890, signups=42, conversionRate=4.7, efficiency="Low"),
    ]
    return channels

@router.get("/kpis", response_model=KPIMetrics)
async def get_kpi_metrics(
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Get key performance indicator metrics.
    """
    return KPIMetrics(
        activationRate=60.5,
        timeToFirstAudit=2.4,  # days
        paidConversionRate=14.2
    )

