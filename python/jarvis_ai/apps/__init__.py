"""Accounts in other apps, such as GitHub, connected per user and used through MCP. See docs/Apps_Setup.md to add one."""

import logging

from jarvis_ai.apps.catalog import APPS
from jarvis_ai.apps.own import OwnApps
from jarvis_ai.apps.own_store import InMemoryOwnStore, OwnRepository
from jarvis_ai.apps.service import AppError, AppLogin, AppsService
from jarvis_ai.apps.store import AppsRepository, InMemoryAppsStore
from jarvis_ai.config.settings import AppKeys

logger = logging.getLogger(__name__)


def build_apps(settings, pool=None) -> AppsService | None:
    """None when no app can be connected. Each app reads its own <ID>_CLIENT_ID and so on, unless Jarvis can register itself there."""
    if not settings.token_encryption_key:
        return None
    base = settings.web_app_url.rstrip("/")
    logins = {}
    for app in APPS:
        keys = AppKeys(_env_prefix=f"{app.id}_")
        if keys.client_id and keys.client_secret:
            logins[app.id] = AppLogin(keys.client_id, keys.client_secret, keys.redirect_uri or f"{base}/apps/{app.id}", keys.app_slug, keys.webhook_secret)
    try:
        apps = AppsService(
            AppsRepository(pool) if pool is not None else InMemoryAppsStore(), logins,
            encryption_key=settings.token_encryption_key, web_app_url=base,
        )
    except ValueError:
        logger.error("Apps are off: TOKEN_ENCRYPTION_KEY must be 32 url-safe base64-encoded bytes")
        return None
    return apps if apps.apps else None


def build_own_apps(settings, pool=None) -> OwnApps | None:
    """Apps users add by address. Needs the key their access is encrypted with, and the web address they come back to."""
    if not settings.token_encryption_key or not settings.web_app_url:
        return None
    try:
        return OwnApps(
            OwnRepository(pool) if pool is not None else InMemoryOwnStore(),
            AppsRepository(pool) if pool is not None else InMemoryAppsStore(),
            encryption_key=settings.token_encryption_key, web_app_url=settings.web_app_url,
        )
    except ValueError:
        logger.error("Added apps are off: TOKEN_ENCRYPTION_KEY must be 32 url-safe base64-encoded bytes")
        return None


__all__ = ["AppError", "AppLogin", "AppsService", "OwnApps", "build_apps", "build_own_apps"]
