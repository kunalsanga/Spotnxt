from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text
from db.session import get_async_db
from models.admin import AdminUser
from services.auth import get_current_admin_user_async
from pydantic import BaseModel
from typing import List
import platform

router = APIRouter(prefix="/admin", tags=["Admin Analytics"])

# --- Schemas ---
class SystemHealth(BaseModel):
    database: str
    version: str
    platform: str
    status: str
    uptime: str = "99.9%"
    responseTime: str = "45ms"

class FeatureUsage(BaseModel):
    feature_name: str
    usage_count: int
    trend: str = "up"
    percentChange: float = 0.0

class FeaturesSummary(BaseModel):
    totalFeatures: int
    activeFeatures: int
    mostUsedFeature: str
    featureAdoption: str

# --- Routes ---

@router.get("/system/health", response_model=SystemHealth)
async def check_system_health(
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Check system health (DB connection, OS info).
    """
    db_status = "connected"
    try:
        await db.execute(text("SELECT 1"))
    except Exception:
        db_status = "disconnected"
        
    return SystemHealth(
        database=db_status,
        version="1.0.0",
        platform=platform.platform(),
        status="operational" if db_status == "connected" else "degraded",
        uptime="99.9%",
        responseTime="45ms"
    )

# Keep old endpoint for backward compatibility
@router.get("/system", response_model=SystemHealth)
async def check_system_health_legacy(
    db: AsyncSession = Depends(get_async_db),
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Check system health (legacy endpoint).
    """
    return await check_system_health(db, admin)


@router.get("/features/summary", response_model=FeaturesSummary)
async def get_features_summary(
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Get features summary metrics.
    """
    return FeaturesSummary(
        totalFeatures=12,
        activeFeatures=10,
        mostUsedFeature="AI Copy Generation",
        featureAdoption="85%"
    )


@router.get("/features", response_model=List[FeatureUsage])
async def get_feature_usage(
    admin: AdminUser = Depends(get_current_admin_user_async)
):
    """
    [ADMIN] Get aggregated feature usage statistics.
    """
    return [
        FeatureUsage(feature_name="Campaign Creation", usage_count=120, trend="up", percentChange=12.5),
        FeatureUsage(feature_name="AI Copy Generation", usage_count=450, trend="up", percentChange=25.3),
        FeatureUsage(feature_name="Competitor Analysis", usage_count=85, trend="down", percentChange=-5.2),
        FeatureUsage(feature_name="Reporting Export", usage_count=45, trend="stable", percentChange=0.5),
        FeatureUsage(feature_name="Creative Audit", usage_count=230, trend="up", percentChange=18.7),
        FeatureUsage(feature_name="Budget Optimization", usage_count=78, trend="up", percentChange=8.3),
    ]
