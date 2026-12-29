# services/platforms/factory.py
"""
Platform Factory — Adapter Selector (Scenario C)

Given a platform name like "meta" or "google", returns the correct adapter
object. Simple routing logic that keeps the rest of the system clean.

Usage:
    from services.platforms.factory import get_platform_adapter
    
    adapter = get_platform_adapter("meta")
    campaigns = await adapter.fetch_campaigns(account_id, access_token)
    
    adapter = get_platform_adapter("google")
    campaigns = await adapter.fetch_campaigns(customer_id, access_token)
"""

import logging
from typing import Optional
from services.platforms.base import AdsPlatformService

log = logging.getLogger("platform_factory")

# Registry of available platform adapters
_ADAPTER_REGISTRY = {}


def register_adapter(platform_name: str, adapter_class: type):
    """
    Register a platform adapter class in the factory.
    Called at module load time by each adapter's __init__.py.
    """
    _ADAPTER_REGISTRY[platform_name.lower()] = adapter_class
    log.info(f"✅ Registered platform adapter: {platform_name}")


def get_platform_adapter(platform: str, **kwargs) -> AdsPlatformService:
    """
    Returns the correct platform adapter instance.
    
    Args:
        platform: "meta" | "google" | "tiktok" (future)
        **kwargs: Additional kwargs passed to the adapter constructor
        
    Returns:
        An instance of AdsPlatformService (MetaAdapter, GoogleAdapter, etc.)
        
    Raises:
        ValueError: If the platform is not registered
    """
    platform_lower = platform.lower()
    
    # Lazy-load adapters on first use to avoid circular imports
    if not _ADAPTER_REGISTRY:
        _load_adapters()
    
    adapter_class = _ADAPTER_REGISTRY.get(platform_lower)
    
    if not adapter_class:
        available = list(_ADAPTER_REGISTRY.keys())
        raise ValueError(
            f"Unknown platform: '{platform}'. "
            f"Available platforms: {available}"
        )
    
    return adapter_class(**kwargs)


def get_available_platforms() -> list:
    """Return list of registered platform names."""
    if not _ADAPTER_REGISTRY:
        _load_adapters()
    return list(_ADAPTER_REGISTRY.keys())


def _load_adapters():
    """
    Lazy-load all platform adapters.
    Each adapter registers itself via register_adapter() when imported.
    """
    try:
        from services.platforms.meta.adapter import MetaAdapter
        register_adapter("meta", MetaAdapter)
    except ImportError as e:
        log.warning(f"⚠️ Could not load Meta adapter: {e}")
    
    try:
        from services.platforms.google.adapter import GoogleAdapter
        register_adapter("google", GoogleAdapter)
    except ImportError as e:
        log.warning(f"⚠️ Could not load Google adapter: {e}")
