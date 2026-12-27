"""Accounts in other apps, such as GitHub, connected per user and used through MCP. See catalog.py to add one."""

import logging

from jarvis_ai.apps.catalog import APPS
from jarvis_ai.apps.service import AppError, AppLogin, AppsService
from jarvis_ai.apps.store import AppsRepository, InMemoryAppsStore

logger = logging.getLogger(__name__)


def build_apps(settings, pool=None) -> AppsService | None:
    """None when no app is set up. Each app reads its own <ID>_CLIENT_ID, <ID>_CLIENT_SECRET and <ID>_REDIRECT_URI."""
    logins = {}
    for app in APPS:
        client_id, secret = getattr(settings, f"{app.id}_client_id"), getattr(settings, f"{app.id}_client_secret")
        if client_id and secret:
            logins[app.id] = AppLogin(
                client_id, secret, getattr(settings, f"{app.id}_redirect_uri"), getattr(settings, f"{app.id}_app_slug", "")
            )
    if not logins:
        return None
    try:
        return AppsService(
            AppsRepository(pool) if pool is not None else InMemoryAppsStore(), logins, encryption_key=settings.token_encryption_key
        )
    except ValueError:
        logger.error("Apps are off: TOKEN_ENCRYPTION_KEY must be 32 url-safe base64-encoded bytes")
        return None


__all__ = ["AppError", "AppLogin", "AppsService", "build_apps"]
