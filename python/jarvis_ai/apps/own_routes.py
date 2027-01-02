"""HTTP API for apps a user adds by address."""

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, Field

from jarvis_ai.apps.routes import FinishRequest, _user_id
from jarvis_ai.apps.service import AppError

router = APIRouter(prefix="/api/v1/connections/own-apps")


class AddRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    url: str = Field(..., min_length=1, max_length=500)
    key: str = Field("", max_length=4096)
    client_id: str = Field("", max_length=512)
    client_secret: str = Field("", max_length=1024)


class ToolChoice(BaseModel):
    name: str
    version: str
    on: bool
    looks_only: bool


class ChooseRequest(BaseModel):
    tools: list[ToolChoice] = Field(..., max_length=200)
    bots: list[str] = Field(..., max_length=200)


async def _do(request: Request, x_user_id: str | None, work):
    user_id = _user_id(x_user_id)
    own = getattr(request.app.state, "own_apps", None)
    if own is None:
        raise HTTPException(status_code=503, detail="Adding apps isn’t set up on this server yet.")
    try:
        return await work(own, user_id)
    except AppError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.get("")
async def overview(request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    return await _do(request, x_user_id, lambda own, user: own.overview(user))


@router.post("")
async def add(body: AddRequest, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    return await _do(request, x_user_id, lambda own, user: own.add(
        user, body.name, body.url, key=body.key.strip(), client_id=body.client_id.strip(), client_secret=body.client_secret.strip()))


@router.post("/{app_id}/start")
async def start(app_id: str, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    async def work(own, user):
        return {"url": await own.start(user, app_id)}

    return await _do(request, x_user_id, work)


@router.post("/{app_id}/finish")
async def finish(app_id: str, body: FinishRequest, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    return await _do(request, x_user_id, lambda own, user: own.finish(user, app_id, body.code, body.state))


@router.post("/{app_id}/refresh")
async def refresh(app_id: str, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    return await _do(request, x_user_id, lambda own, user: own.refresh(user, app_id))


@router.put("/{app_id}")
async def choose(app_id: str, body: ChooseRequest, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    return await _do(request, x_user_id, lambda own, user: own.choose(user, app_id, [t.model_dump() for t in body.tools], body.bots))


@router.delete("/{app_id}")
async def remove(app_id: str, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    async def work(own, user):
        await own.remove(user, app_id)
        return {"removed": True}

    return await _do(request, x_user_id, work)
