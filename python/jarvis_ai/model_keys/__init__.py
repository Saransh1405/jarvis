"""Users can bring their own AI provider key and choose the model."""

import logging

from jarvis_ai.config.settings import Settings
from jarvis_ai.llm.base import LLMProvider
from jarvis_ai.model_keys.service import ModelKeys, build_user_llm
from jarvis_ai.model_keys.store import InMemoryModelKeys, ModelKeysRepository

logger = logging.getLogger(__name__)


def build_model_keys(settings: Settings, pool=None, meter=None) -> ModelKeys | None:
    """None when there is no encryption key to protect saved keys with."""
    if not settings.token_encryption_key:
        return None
    try:
        return ModelKeys(
            ModelKeysRepository(pool) if pool is not None else InMemoryModelKeys(),
            encryption_key=settings.token_encryption_key,
            meter=meter,
            build=lambda provider, key, model: build_user_llm(provider, key, model, settings.llm_max_tokens),
        )
    except ValueError:
        logger.error("own API keys are off: TOKEN_ENCRYPTION_KEY must be 32 url-safe base64-encoded bytes")
        return None


async def llm_for(model_keys: ModelKeys | None, user_id: str | None, default: LLMProvider) -> LLMProvider:
    """The model this user's request runs on."""
    if model_keys is None:
        return default
    return await model_keys.for_user(user_id) or default


__all__ = ["ModelKeys", "build_model_keys", "llm_for"]
