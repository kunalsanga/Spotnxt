# services/platforms/__init__.py
"""
Multi-Platform Abstraction Layer (Scenario C)

This package provides a unified interface for interacting with multiple
ad platforms (Meta, Google, future TikTok/LinkedIn). All platform-specific
logic is hidden behind a common AdsPlatformService interface.

Usage:
    from services.platforms.factory import get_platform_adapter
    adapter = get_platform_adapter("meta", db=db, user_id=user_id)
    campaigns = await adapter.fetch_campaigns(account_id)
"""
