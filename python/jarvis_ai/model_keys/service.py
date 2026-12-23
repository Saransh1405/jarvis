"""Users' own provider keys: check, save, and build the model each user's requests run on."""

import asyncio
import logging
import re
from collections.abc import Callable

from cryptography.fernet import Fernet, InvalidToken

from jarvis_ai.llm.anthropic_provider import AnthropicProvider
from jarvis_ai.llm.base import LLMProvider, ModelKeyError
from jarvis_ai.llm.errors import explain_model_error
from jarvis_ai.llm.gemini_provider import DEFAULT_GEMINI_BASE_URL, GeminiProvider
from jarvis_ai.llm.openai_provider import OpenAIProvider
from jarvis_ai.llm.usage import usage_scope
from jarvis_ai.model_keys.store import ModelKey

logger = logging.getLogger(__name__)

# Fixed addresses. The server's LLM_BASE_URL (possibly a proxy) must never see a user's key,
# and users cannot point the server at an address of their choosing.
PROVIDERS: dict[str, str] = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com",
    "gemini": DEFAULT_GEMINI_BASE_URL,
    "openrouter": "https://openrouter.ai/api/v1",
}
CHECK_TIMEOUT = 45
_KEY = re.compile(r"[\x21-\x7e]{8,500}")
_NOT_CHAT = re.compile(
    r"embed|tts|whisper|dall-e|image|imagen|veo|audio|realtime|moderation|transcribe|sora|davinci|babbage|aqa",
    re.IGNORECASE,
)
_PROBE_TOOL = {
    "type": "function",
    "function": {
        "name": "get_time",
        "description": "Get the current time.",
        "parameters": {"type": "object", "properties": {}},
    },
}

BuildLLM = Callable[[str, str, str], LLMProvider]


def build_user_llm(provider: str, key: str, model: str, max_tokens: int = 4096) -> LLMProvider:
    base_url = PROVIDERS[provider]
    if provider == "anthropic":
        return AnthropicProvider(api_key=key, model=model, max_tokens=max_tokens, base_url=base_url)
    if provider == "gemini":
        return GeminiProvider(api_key=key, model=model, base_url=base_url)
    return OpenAIProvider(api_key=key, model=model, base_url=base_url, provider_label=provider)


class ModelKeys:
    def __init__(self, store, *, encryption_key: str, meter=None, build: BuildLLM = build_user_llm) -> None:
        self._store = store
        self._fernet = Fernet(encryption_key)
        self._meter = meter
        self._build = build
        # user_id -> (row it was built from, provider). A changed row rebuilds it.
        self._cache: dict[str, tuple[ModelKey, LLMProvider]] = {}

    async def for_user(self, user_id: str | None) -> LLMProvider | None:
        """The user's chosen model, or None to use the server's. Never falls back on a bad key."""
        if not user_id:
            return None
        row = next((k for k in await self._store.list(user_id) if k.active), None)
        if row is None:
            self._cache.pop(user_id, None)
            return None
        cached = self._cache.get(user_id)
        if cached and cached[0] == row:
            return cached[1]
        llm = self._make(row.provider, self._decrypt(row), row.model)
        self._cache[user_id] = (row, llm)
        return llm

    async def in_use(self, user_id: str) -> bool:
        return any(k.active for k in await self._store.list(user_id))

    async def list(self, user_id: str) -> list[dict]:
        return [
            {"provider": k.provider, "model": k.model, "hint": k.key_hint, "active": k.active}
            for k in await self._store.list(user_id)
        ]

    async def models(self, user_id: str, provider: str, key: str | None) -> list[str]:
        """Models this key can use, for the picker."""
        llm = self._make(provider, await self._key(user_id, provider, key), "")
        names = await self._ask_provider(llm, llm.list_models())
        return sorted({n for n in names if not _NOT_CHAT.search(n)})

    async def save(self, user_id: str, provider: str, model: str, key: str | None) -> None:
        """Try the key and model with one tiny request, then save and switch to it."""
        secret = await self._key(user_id, provider, key)
        llm = self._make(provider, secret, model.strip())
        with usage_scope("key_check", user_id=user_id):
            await self._ask_provider(
                llm, llm.agent_turn([{"role": "user", "content": "Reply with OK."}], [_PROBE_TOOL])
            )
        await self._store.save_active(
            ModelKey(
                user_id=user_id,
                provider=provider,
                model=model.strip(),
                key_enc=self._fernet.encrypt(secret.encode()).decode(),
                key_hint=secret[-4:],
                active=True,
            )
        )

    async def use(self, user_id: str, provider: str | None) -> None:
        if provider is not None:
            await self._row(user_id, provider)
        await self._store.set_active(user_id, provider)

    async def delete(self, user_id: str, provider: str) -> None:
        await self._store.delete(user_id, provider)
        self._cache.pop(user_id, None)

    # ---------- helpers ----------

    def _make(self, provider: str, key: str, model: str) -> LLMProvider:
        llm = self._build(provider, key, model)
        llm.meter = self._meter
        llm.user_key = True
        return llm

    async def _ask_provider(self, llm: LLMProvider, call):
        try:
            return await asyncio.wait_for(call, timeout=CHECK_TIMEOUT)
        except Exception as exc:
            logger.warning("model key check failed provider=%s error=%s", llm.name, type(exc).__name__)
            raise ModelKeyError(
                explain_model_error(exc, llm) or "Couldn’t get an answer from that provider. Try again in a moment."
            ) from None

    async def _key(self, user_id: str, provider: str, key: str | None) -> str:
        if key is None or not key.strip():
            return self._decrypt(await self._row(user_id, provider))
        if not _KEY.fullmatch(key.strip()):
            raise ModelKeyError("That doesn’t look like an API key. Copy it again from your provider.")
        return key.strip()

    async def _row(self, user_id: str, provider: str) -> ModelKey:
        row = next((k for k in await self._store.list(user_id) if k.provider == provider), None)
        if row is None:
            raise ModelKeyError("Enter an API key for this provider first.")
        return row

    def _decrypt(self, row: ModelKey) -> str:
        try:
            return self._fernet.decrypt(row.key_enc.encode()).decode()
        except InvalidToken:
            logger.error("cannot decrypt model key user_id=%s; was TOKEN_ENCRYPTION_KEY changed?", row.user_id)
            raise ModelKeyError("I can’t read your saved API key. Enter it again in Settings, AI model.") from None
