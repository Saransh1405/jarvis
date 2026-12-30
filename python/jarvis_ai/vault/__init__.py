"""The user's saved logins and API keys. Bots use them and never see them. See docs/Vault_Setup.md."""

import logging

from jarvis_ai.config.settings import Settings
from jarvis_ai.vault.seal import Sealer
from jarvis_ai.vault.service import Vault, VaultError
from jarvis_ai.vault.store import InMemoryVaultStore, VaultRepository

logger = logging.getLogger(__name__)


def build_vault(settings: Settings, pool=None, browsers=None) -> Vault | None:
    """None when there is no key to protect it with."""
    if not settings.vault_encryption_key.strip():
        return None
    try:
        sealer = Sealer(settings.vault_encryption_key)
    except ValueError:
        logger.error("the login vault is off: VAULT_ENCRYPTION_KEY must be 32 url-safe base64-encoded bytes")
        return None
    vault = Vault(VaultRepository(pool) if pool is not None else InMemoryVaultStore(), sealer, private_ok=settings.browser_provider == "local")
    if browsers is not None:
        browsers.vault = vault
    return vault


__all__ = ["InMemoryVaultStore", "Vault", "VaultError", "VaultRepository", "build_vault"]
