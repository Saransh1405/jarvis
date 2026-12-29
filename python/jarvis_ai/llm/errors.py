"""Say in plain words why a model call failed."""

import anthropic
import openai

from jarvis_ai.llm.base import LLMProvider, ModelKeyError

BUSY = "The AI model isn’t answering right now, probably because it’s busy. Wait a minute, then send your message again."

_NAMES = {"openai": "OpenAI", "anthropic": "Anthropic", "gemini": "Gemini", "openrouter": "OpenRouter"}


def explain_model_error(exc: Exception, llm: LLMProvider | None) -> str | None:
    """Words for the user when it is their own key; None when it is the server's problem."""
    if isinstance(exc, ModelKeyError):
        return str(exc)
    if llm is None or not llm.user_key:
        return None
    name = _NAMES.get(llm.name, llm.name)
    if isinstance(exc, (TimeoutError, openai.APIConnectionError, anthropic.APIConnectionError)):
        return f"{name} didn’t answer. Try again in a moment."
    if not isinstance(exc, (openai.APIStatusError, anthropic.APIStatusError)):
        return None
    # Newer client versions leave the error code out of the message; it is always in the body.
    status, detail = exc.status_code, f"{exc} {exc.body}".lower()
    if status == 401 or "api key not valid" in detail or "api_key_invalid" in detail:
        return f"{name} refused your API key. Check it in Settings, AI model."
    if status == 402 or "insufficient_quota" in detail or "credit balance" in detail:
        return f"Your {name} account is out of credit. Add credit there, or switch models in Settings."
    if status == 403:
        return f"Your {name} key isn’t allowed to use {llm.model or 'this'}."
    if status == 404:
        return f"{name} doesn’t have a model called “{llm.model}” for your key."
    if status == 429:
        return f"{name} is limiting your key right now. Try again in a minute."
    if status >= 500:
        return f"{name} is having problems. Try again in a moment."
    return f"{name} couldn’t use “{llm.model}”. Pick a chat model that supports tools, and images if you attached one."
