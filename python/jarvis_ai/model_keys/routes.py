"""HTTP API for a user's own model keys. A saved key is never sent back, only its last 4 characters."""

from typing import Literal

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, Field, SecretStr

from jarvis_ai.llm.base import ModelKeyError
from jarvis_ai.model_keys.service import ModelKeys

router = APIRouter(prefix="/api/v1/model-keys")

Provider = Literal["openai", "anthropic", "gemini", "openrouter"]


class ModelsRequest(BaseModel):
    provider: Provider
    key: SecretStr | None = None


class SaveRequest(BaseModel):
    model: str = Field(..., min_length=1, max_length=200, pattern=r"^\s*[A-Za-z0-9][\w.:/@~+-]*\s*$")
    key: SecretStr | None = None


class ActiveRequest(BaseModel):
    provider: Provider | None  # None is Jarvis's own model


def _user_id(x_user_id: str | None) -> str:
    if not x_user_id:
        raise HTTPException(status_code=401, detail="user_id required")
    return x_user_id


def _service(request: Request) -> ModelKeys:
    service = getattr(request.app.state, "model_keys", None)
    if service is None:
        raise HTTPException(status_code=503, detail="This server can’t store API keys yet.")
    return service


def _plain(key: SecretStr | None) -> str | None:
    return key.get_secret_value() if key is not None else None


async def _overview(request: Request, user_id: str) -> dict:
    service = getattr(request.app.state, "model_keys", None)
    default = request.app.state.orchestrator.llm
    return {
        "configured": service is not None,
        "default": {"provider": default.name, "model": default.model},
        "keys": await service.list(user_id) if service is not None else [],
    }


@router.get("")
async def list_keys(
    request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")
) -> dict:
    return await _overview(request, _user_id(x_user_id))


@router.post("/models")
async def list_models(
    body: ModelsRequest,
    request: Request,
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
) -> dict:
    user_id = _user_id(x_user_id)
    try:
        return {"models": await _service(request).models(user_id, body.provider, _plain(body.key))}
    except ModelKeyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.post("/active")
async def set_active(
    body: ActiveRequest,
    request: Request,
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
) -> dict:
    user_id = _user_id(x_user_id)
    try:
        await _service(request).use(user_id, body.provider)
    except ModelKeyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return await _overview(request, user_id)


@router.put("/{provider}")
async def save_key(
    provider: Provider,
    body: SaveRequest,
    request: Request,
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
) -> dict:
    user_id = _user_id(x_user_id)
    try:
        await _service(request).save(user_id, provider, body.model, _plain(body.key))
    except ModelKeyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return await _overview(request, user_id)


@router.delete("/{provider}")
async def delete_key(
    provider: Provider,
    request: Request,
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
) -> dict:
    user_id = _user_id(x_user_id)
    await _service(request).delete(user_id, provider)
    return await _overview(request, user_id)
