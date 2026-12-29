# services/platforms/factory.py
"""
Platform Factory — Simple routing logic.

Given a platform name like "meta" or "google", returns the correct
adapter object. This is the single entry point for all platform-specific logic.

Usage:
    from services.platforms.factory import get_platform_adapter
    
    adapter = get_platform_adapter("meta")
    campaigns = await adapter.fetch_campaigns(account_id, credentials)
    
    adapter = get_platform_adapter("google")
    campaigns = await adapter.fetch_campaigns(account_id, credentials)
"""

import logging
from typing import Optional

from services.platforms.base import AdsPlatformService

logger = logging.getLogger(__name__)

# Registry of available platform adapters (populated lazily)
_adapter_registry: dict[str, AdsPlatformService] = {}


def register_adapter(platform_name: str, adapter: AdsPlatformService) -> None:
    """
    Register a platform adapter. Called during app startup or 
    when importing platform-specific modules.
    """
    _adapter_registry[platform_name.lower()] = adapter
    logger.info(f"✅ Registered platform adapter: {platform_name}")


def get_platform_adapter(platform_name: str) -> AdsPlatformService:
    """
    Get the adapter for a given platform.
    
    Args:
        platform_name: "meta" or "google" (case-insensitive)
        
    Returns:
        The platform's AdsPlatformService adapter
        
    Raises:
        ValueError: If the platform is not supported/registered
    """
    key = platform_name.lower().strip()

    # Lazy-load adapters on first request (avoids circular imports)
    if not _adapter_registry:
        _load_adapters()

    if key not in _adapter_registry:
        available = list(_adapter_registry.keys()) or ["none registered"]
        raise ValueError(
            f"Unsupported platform: '{platform_name}'. "
            f"Available platforms: {available}"
        )

    return _adapter_registry[key]


def get_available_platforms() -> list[str]:
    """Return list of registered platform names."""
    if not _adapter_registry:
        _load_adapters()
    return list(_adapter_registry.keys())


def _load_adapters() -> None:
    """
    Lazy-load all available platform adapters.
    This avoids circular imports and only loads what's installed.
    """
    # --- Meta Adapter ---
    try:
        from services.platforms.meta.adapter import MetaAdapter
        _adapter_registry["meta"] = MetaAdapter()
        logger.info("✅ Meta adapter loaded")
    except ImportError as e:
        logger.warning(f"⚠️ Meta adapter not available: {e}")

    # --- Google Adapter ---
    try:
        from services.platforms.google.adapter import GoogleAdapter
        _adapter_registry["google"] = GoogleAdapter()
        logger.info("✅ Google adapter loaded")
    except ImportError as e:
        logger.warning(f"⚠️ Google adapter not available: {e}")

    # --- Future: TikTok, LinkedIn, etc. ---
    # try:
    #     from services.platforms.tiktok.adapter import TikTokAdapter
    #     _adapter_registry["tiktok"] = TikTokAdapter()
    # except ImportError:
    #     pass
