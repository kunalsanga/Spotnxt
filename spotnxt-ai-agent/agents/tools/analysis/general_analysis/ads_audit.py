# agents/tools/analysis/general_analysis/ads_audit.py
"""
Platform-Aware Ads Audit Node.

This is the universal "fetch data" node that replaces the hardcoded
meta_ads_audit_node as the entry point for the audit pipeline.

It checks state["platform"] and routes to:
  - "meta"   → Uses the existing meta_ads_audit_node (unchanged)
  - "google" → Fetches data via the Google adapter + normalizer

The output is always the SAME shape: state["meta_ads_data"] is populated
with a list of campaign dicts that have "daily_summaries", "ad_sets", etc.
This means ALL downstream tools (rules_engine, insights_generator, etc.)
work without ANY changes.

NOTE: We reuse the key "meta_ads_data" even for Google data because
renaming it would break every downstream tool. The normalizer ensures
the data shape is identical regardless of platform.
"""

import logging
from typing import Dict, Any

from langchain_core.runnables import RunnableConfig
from agents.state import AgentState
from agents.utils import get_task_logger

logger = logging.getLogger(__name__)


async def ads_audit_node(state: AgentState, config: RunnableConfig) -> Dict[str, Any]:
    """
    Universal data fetch node.
    Routes to Meta or Google based on state["platform"].
    """
    platform = (state.get("platform") or "meta").lower()

    if platform == "google":
        return await _google_audit(state, config)
    else:
        # Default: Meta (backward compatible)
        from agents.tools.analysis.general_analysis.meta_ads_audit import meta_ads_audit_node
        return await meta_ads_audit_node(state, config)


async def _google_audit(state: AgentState, config: RunnableConfig) -> Dict[str, Any]:
    """
    Fetch Google Ads data and normalize it into the universal format
    that downstream tools expect.
    """
    status_logger = get_task_logger(config)
    await status_logger.start_step("Fetching Google Ads Data")

    ad_account_id = str(state.get("ad_account_id", ""))
    user_id = state.get("user_id")

    logger.info(f"[GOOGLE AUDIT] Starting for account={ad_account_id}, user={user_id}")

    # -------------------------------------------------
    # CACHE SHORT-CIRCUIT
    # -------------------------------------------------
    if isinstance(state.get("meta_ads_data"), list) and state["meta_ads_data"]:
        campaigns = state["meta_ads_data"]
        if campaigns and isinstance(campaigns[0], dict) and "ad_sets" in campaigns[0]:
            logger.info("[GOOGLE AUDIT] Using cached data from state")
            await status_logger.complete_step("Using cached Google Ads data")
            return {}

    try:
        # Get Google credentials from DB
        from db.session import AsyncSessionLocal
        from sqlalchemy import select
        from models.google.google_ad_account import GoogleAdAccount

        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(GoogleAdAccount).where(
                    GoogleAdAccount.google_customer_id == ad_account_id,
                    GoogleAdAccount.user_id == user_id,
                )
            )
            account = result.scalar_one_or_none()

            if not account:
                # Try without user filter (for customer IDs passed directly)
                result = await db.execute(
                    select(GoogleAdAccount).where(
                        GoogleAdAccount.google_customer_id == ad_account_id,
                    )
                )
                account = result.scalar_one_or_none()

        if not account:
            logger.error(f"[GOOGLE AUDIT] No Google Ads account found: {ad_account_id}")
            await status_logger.complete_step("Google Ads account not found")
            return {"error": f"Google Ads account not found: {ad_account_id}"}

        if not account.oauth_refresh_token:
            logger.error("[GOOGLE AUDIT] No refresh token available")
            await status_logger.complete_step("No Google refresh token")
            return {"error": "No Google refresh token. Please re-link your account."}

        # Fetch data via Google adapter
        from services.platforms.google.adapter import GoogleAdapter
        from services.platforms.normalizer import normalized_campaigns_to_dicts

        adapter = GoogleAdapter()
        credentials = {
            "refresh_token": account.oauth_refresh_token,
            "customer_id": account.google_customer_id,
            "login_customer_id": getattr(account, "manager_customer_id", None),
        }

        # Fetch normalized campaigns
        normalized = await adapter.fetch_campaigns(ad_account_id, credentials)

        # Convert to dict format that downstream tools expect
        campaigns_dicts = normalized_campaigns_to_dicts(normalized)

        # Filter to ENABLED campaigns (Google's "ACTIVE")
        clean_data = [
            c for c in campaigns_dicts
            if c.get("status") in ("ENABLED", "ACTIVE")
        ]

        logger.info(f"[GOOGLE AUDIT] Fetched {len(clean_data)} active campaigns")

        # Get account info
        account_info = await adapter.get_account_info(ad_account_id, credentials)

        await status_logger.complete_step(
            f"Fetched {len(clean_data)} Google Ads campaigns"
        )

        return {
            "meta_ads_data": clean_data,  # Reuse same key for backward compatibility
            "ad_account_currency": account_info.currency,
            "ad_account_timezone": account_info.timezone,
            "platform": "google",
        }

    except Exception as e:
        logger.exception("Google Ads audit fetch failed")
        await status_logger.add_detail(str(e), icon="❌")
        return {"error": str(e)}
