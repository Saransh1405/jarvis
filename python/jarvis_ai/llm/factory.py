"""Factory — select LLM provider from application settings."""

from jarvis_ai.config.settings import Settings
from jarvis_ai.llm.anthropic_provider import AnthropicProvider
from jarvis_ai.llm.base import LLMProvider
from jarvis_ai.llm.gemini_provider import GeminiProvider
from jarvis_ai.llm.openai_provider import OpenAIProvider
from jarvis_ai.llm.stub import StubLLMProvider
from jarvis_ai.observability.usage_meter import UsageMeter

_PROVIDER_DEFAULT_MODELS: dict[str, str] = {
    "stub": "stub-model",
    "openai": "gpt-4o-mini",
    "anthropic": "claude-sonnet-4-20250514",
    "gemini": "gemini-3.8-flash",
}


class LLMProviderError(ValueError):
    """Raised when provider configuration is invalid."""


def resolve_model(provider: str, configured_model: str) -> str:
    """Pick model: explicit LLM_MODEL, else provider default."""
    normalized = configured_model.strip()
    if normalized and normalized != "stub-model":
        return normalized
    return _PROVIDER_DEFAULT_MODELS.get(provider, configured_model)


def create_llm_provider(
    settings: Settings,
    meter: UsageMeter | None = None,
    model: str | None = None,
) -> LLMProvider:
    """
    Build the active LLM provider from settings. Token usage goes to `meter`.

    Set LLM_PROVIDER to `stub`, `openai`, `anthropic`, or `gemini`.
    API keys: OPENAI_API_KEY / ANTHROPIC_API_KEY / GEMINI_API_KEY, or LLM_API_KEY.
    Optional LLM_BASE_URL for OpenAI-compatible proxies (OpenRouter, xAI).
    `model` overrides LLM_MODEL, e.g. for the small model task steps run on.
    """
    llm = _build_provider(settings, model)
    llm.meter = meter
    return llm


def _build_provider(settings: Settings, model_override: str | None = None) -> LLMProvider:
    provider = settings.llm_provider.strip().lower()
    model = resolve_model(provider, model_override or settings.llm_model)
    base_url = settings.llm_base_url.strip() or None

    if provider == "stub":
        return StubLLMProvider(model=model)

    if provider == "openai":
        api_key = settings.openai_api_key or settings.llm_api_key
        if not api_key:
            raise LLMProviderError(
                "OpenAI provider requires OPENAI_API_KEY or LLM_API_KEY"
            )
        return OpenAIProvider(api_key=api_key, model=model, base_url=base_url)

    if provider == "gemini":
        api_key = settings.gemini_api_key or settings.llm_api_key
        if not api_key:
            raise LLMProviderError(
                "Gemini provider requires GEMINI_API_KEY or LLM_API_KEY"
            )
        return GeminiProvider(api_key=api_key, model=model, base_url=base_url)

    if provider == "anthropic":
        api_key = settings.anthropic_api_key or settings.llm_api_key
        if not api_key:
            raise LLMProviderError(
                "Anthropic provider requires ANTHROPIC_API_KEY or LLM_API_KEY"
            )
        return AnthropicProvider(
            api_key=api_key,
            model=model,
            max_tokens=settings.llm_max_tokens,
        )

    raise LLMProviderError(
        f"Unknown LLM_PROVIDER '{settings.llm_provider}'. "
        "Use stub, openai, anthropic, or gemini."
    )
