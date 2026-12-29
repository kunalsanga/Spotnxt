# ------------------------------------------------------------------
# WINDOWS EVENT LOOP FIX (MUST BE FIRST)
# ------------------------------------------------------------------
import sys
if sys.platform == "win32":
    import asyncio
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

# ------------------------------------------------------------------
# Standard library imports
# ------------------------------------------------------------------
import os
import logging
from contextlib import asynccontextmanager

# ------------------------------------------------------------------
# Third-party imports
# ------------------------------------------------------------------
import uvicorn
from fastapi import FastAPI, status
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from middleware.utm_tracker import UTMTrackerMiddleware

# ------------------------------------------------------------------
# Application imports
# ------------------------------------------------------------------
from config import settings, validate_required_settings
from db.session import async_engine
from db.base import Base

import models.user
import models.payment
import models.chat_history
import models.meta.ad_accounts
import models.subscription
import models.agent_task
import models.admin # Register Admin Model
import models.partner # Register Partner Model
import models.partner_commission # Register Partner Commission Model
import models.partner_payout # Register Partner Payout Model
import models.coupon_usage # Register CouponUsage Model

from api.routes import (
    auth,
    user,
    payment,
    refferal,
    subscription,
    dashboard,
    credits,
)
from api.routes.meta import ads, campaigns
from api.routes.admin import (
    auth as admin_auth,
    tools as admin_tools,
    clients as admin_clients,
    partners as admin_partners, 
    campaigns as admin_campaigns,
    monitoring as admin_monitoring,
    credits as admin_credits,
    analytics as admin_analytics,
    search as admin_search,
    overview as admin_overview,
    billing as admin_billing,
    coupons as admin_coupons,
)
from api.routes.partner import (
    auth as partner_auth,
    dashboard as partner_dashboard,
)
from api.routes.agent import router as agent_router
from api.routes.web_scraper import router as web_scraper_router
from api.routes.google.google_agent_routes import router as google_agent_router
from api.routes.google.google_campaign_routes import router as google_campaign_router
from api.routes.google.google_auth_routes import router as google_auth_router
from api.routes.brands import router as brands_router
from api.routes.meta.campaign_creation import router as campaign_creation_router
from api.routes.meta.campaign_edit import router as campaign_edit_router
from api.routes.meta.audit_recommendations import router as audit_recommendations_router
from api.routes.meta.audiences import router as audiences_router
from api.routes.meta.jobs import router as jobs_router
from api.routes.meta.lead_forms import router as lead_forms_router
from api.routes.comparison import router as comparison_router
from api.routes.meta.whatsapp import router as whatsapp_router
from api.routes.webhooks import router as webhooks_router

# --- Google Ads SDK Routes ---
from api.routes.google.google_auth_routes import router as google_auth_router

# ------------------------------------------------------------------
# Logging configuration
# ------------------------------------------------------------------
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ------------------------------------------------------------------
# Lifespan (startup / shutdown)
# ------------------------------------------------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("🚀 Application startup initiated")

    validate_required_settings([
        "SYNC_DATABASE_URL",
        "ASYNC_DATABASE_URL",
        "JWT_SECRET",
        "BACKEND_URL",
        "FRONTEND_URL",
    ])

    logger.info("✅ Required environment variables validated")

    yield  # ------------------- APP IS RUNNING ---------------------

    logger.info("🛑 Application shutdown started")

    if async_engine:
        await async_engine.dispose()
        logger.info("🧹 Async DB engine disposed")

# ------------------------------------------------------------------
# FastAPI app
# ------------------------------------------------------------------
app = FastAPI(
                title="SpotNXT Research & Optimization AI",
                version="1.0.0",
                description="An expert multi-domain AI agent for Meta Ads research and optimization.",
                lifespan=lifespan,
            )

app.add_middleware(UTMTrackerMiddleware)

# ------------------------------------------------------------------
# Multipart Fix Middleware
# Fixes a known Postman bug where Content-Type header is dropped
# for form-data requests. Detects boundary from body and injects it.
# ------------------------------------------------------------------
class MultipartFixMiddleware:
    """Injects Content-Type when body is multipart but header is missing."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers", []))
        has_ct = b"content-type" in headers

        if has_ct:
            await self.app(scope, receive, send)
            return

        # No Content-Type — peek at the body to detect multipart
        body_chunks = []
        first_line = b""

        async def peek_receive():
            msg = await receive()
            if msg["type"] == "http.request":
                body_chunks.append(msg)
                chunk = msg.get("body", b"")
                nonlocal first_line
                if not first_line and chunk:
                    first_line = chunk[:100]
            return msg

        # Get first chunk
        first_msg = await peek_receive()

        if first_line.startswith(b"--"):
            # Body format: "--{boundary}\r\n..." — strip the leading "--" to get the boundary
            raw_boundary = first_line.split(b"\r\n")[0][2:]  # skip first 2 chars "--"
            ct_value = f"multipart/form-data; boundary={raw_boundary.decode('latin-1')}"

            # Re-create scope with injected Content-Type
            new_headers = list(scope.get("headers", []))
            new_headers.append((b"content-type", ct_value.encode("latin-1")))
            scope = dict(scope, headers=new_headers)

        # Replay peeked body
        replayed = False

        async def replay_receive():
            nonlocal replayed
            if not replayed and body_chunks:
                replayed = True
                return body_chunks[0]
            return await receive()

        await self.app(scope, replay_receive, send)

app.add_middleware(MultipartFixMiddleware)

# ------------------------------------------------------------------
# CORS configuration (FINAL & SAFE)
# ------------------------------------------------------------------
ALLOWED_ORIGINS = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "https://uat.app.spotnxt.com",
    "http://localhost:4321",
    "https://app.spotnxt.com",
    "http://localhost:5173",
    "http://localhost:8000",
    "https://admin.spotnxt.com",
    "https://partner.spotnxt.com",
    "http://localhost:5174",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ------------------------------------------------------------------
# GLOBAL PREFLIGHT HANDLER (VERY IMPORTANT)
# ------------------------------------------------------------------
@app.options("/{full_path:path}")
async def preflight_handler():
    return JSONResponse(status_code=200)

# ------------------------------------------------------------------
# Health check
# ------------------------------------------------------------------
@app.get("/health", status_code=status.HTTP_200_OK, tags=["System"])
def health_check():
    return {"status": "ok", "message": "Application is healthy"}

# ------------------------------------------------------------------
# Routers
# ------------------------------------------------------------------
app.include_router(auth.router, prefix="/api", tags=["Authentication"])
app.include_router(user.router, prefix="/api", tags=["User Management"])
app.include_router(ads.router, prefix="/api", tags=["Meta Ads Data"])
app.include_router(payment.router, prefix="/api", tags=["Payment"])
app.include_router(refferal.router, prefix="/api", tags=["Referral"])
app.include_router(agent_router, prefix="/api", tags=["AI Agent"])
app.include_router(campaigns.router, prefix="/api", tags=["Campaign Live"])
app.include_router(subscription.router, prefix="/api", tags=["Subscription"])
app.include_router(credits.router, prefix="/api", tags=["Credits"])
app.include_router(admin_tools.router, prefix="/api", tags=["Admin Tools"])
app.include_router(admin_auth.router, prefix="/api", tags=["Admin Auth"])
app.include_router(admin_clients.router, prefix="/api", tags=["Admin Clients"])
app.include_router(admin_partners.router, prefix="/api", tags=["Admin Partners"])
app.include_router(admin_campaigns.router, prefix="/api", tags=["Admin Campaigns"])
app.include_router(admin_monitoring.router, prefix="/api", tags=["Admin Monitoring"])
app.include_router(admin_credits.router, prefix="/api", tags=["Admin Credits"])
app.include_router(admin_analytics.router, prefix="/api", tags=["Admin Analytics"])
app.include_router(admin_search.router, prefix="/api", tags=["Admin Search"])
app.include_router(admin_overview.router, prefix="/api", tags=["Admin Overview"])
app.include_router(admin_billing.router, prefix="/api", tags=["Admin Billing"])
app.include_router(admin_coupons.router, prefix="/api", tags=["Admin Coupons"])
app.include_router(dashboard.router, prefix="/api", tags=["Dashboard"])

# --- User Invoice API ---
from api.routes.invoice import router as invoice_router
app.include_router(invoice_router, prefix="/api", tags=["Invoice"])

# --- Channel Partner Portal ---
app.include_router(partner_auth.router, prefix="/api", tags=["Partner Auth"])
app.include_router(partner_dashboard.router, prefix="/api", tags=["Partner Dashboard"])
app.include_router(web_scraper_router, prefix="/api", tags=["Web Scraper"])
app.include_router(campaign_creation_router, prefix="/api", tags=["Campaign Creation"])
app.include_router(campaign_edit_router, prefix="/api", tags=["Campaign Edit"])
app.include_router(audit_recommendations_router, prefix="/api", tags=["Campaign Optimization"])
app.include_router(brands_router, prefix="/api/brands", tags=["Brand Intelligence"])
app.include_router(comparison_router, prefix="/api", tags=["Comparison & Optimization"])

# --- Google Apps Routers ---
app.include_router(google_auth_router, prefix="/api", tags=["Google Ads Auth"])

# --- Audience & Job Management ---
app.include_router(audiences_router, prefix="/api", tags=["Audiences"])
app.include_router(jobs_router, prefix="/api", tags=["Jobs"])

# --- Retargeting ---
from api.routes.meta.retargeting import router as retargeting_router
app.include_router(retargeting_router, prefix="/api", tags=["Retargeting"])

# --- Lead Forms ---
app.include_router(lead_forms_router, prefix="/api", tags=["Meta Lead Forms"])

# --- AI Image Generation ---
from api.routes.meta.images import router as images_router
app.include_router(images_router, prefix="/api", tags=["AI Image Generation"])

# --- Creative Asset Compositing (NEW — Upload photo/logo + composite ads) ---
from api.routes.meta.creative_assets import router as creative_assets_router
app.include_router(creative_assets_router, prefix="/api", tags=["Creative Assets"])

# --- Budget Tracking & Alerts ---
from api.routes.meta.budget import router as budget_router
app.include_router(budget_router, prefix="/api", tags=["Budget Tracking"])

# --- AI Video Generation ---
from api.routes.meta.video_ads import router as video_ads_router
app.include_router(video_ads_router, prefix="/api", tags=["Video Creatives"])

# --- Organic Media (Use FB/IG posts for ads) ---
from api.routes.meta.organic_media import router as organic_media_router
app.include_router(organic_media_router, prefix="/api", tags=["Organic Media"])

# --- Deep Audit & Auto-Fix ---
from api.routes.meta.deep_audit import router as deep_audit_router
app.include_router(deep_audit_router, prefix="/api", tags=["Deep Audit & Auto-Fix"])

# --- WhatsApp & Webhooks ---
app.include_router(whatsapp_router, prefix="/api", tags=["WhatsApp Automation"])
app.include_router(webhooks_router, prefix="/api", tags=["Webhooks"])

# ------------------------------------------------------------------
# Local execution
# ------------------------------------------------------------------
if __name__ == "__main__":
    port = int(os.getenv("PORT", 8080))
    reload_enabled = settings.ENV == "local"

    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=port,
        reload=reload_enabled,
    )
