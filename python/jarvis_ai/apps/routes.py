"""HTTP API for connecting and disconnecting apps."""

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, Field

from jarvis_ai.apps.catalog import APPS, BY_ID, App
from jarvis_ai.apps.service import AppError, AppsService, view
from jarvis_ai.bots.routes import RuleOut

router = APIRouter(prefix="/api/v1/connections/apps")


class FinishRequest(BaseModel):
    code: str = Field(..., min_length=1, max_length=2048)
    state: str = Field(..., min_length=1, max_length=256)


class AppOut(BaseModel):
    id: str
    name: str
    configured: bool
    status: str | None  # active | expired
    account: str | None
    manage_url: str | None  # where the user picks what Jarvis may see
    manage_label: str
    about: str
    can: list[str]
    wont: list[str]
    lose: str
    rules: list[RuleOut]  # for a bot made by hand


def _user_id(x_user_id: str | None) -> str:
    if not x_user_id:
        raise HTTPException(status_code=401, detail="user_id required")
    return x_user_id


def _find(request: Request, app_id: str) -> tuple[AppsService, App]:
    app = BY_ID.get(app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="app not found")
    apps = getattr(request.app.state, "apps", None)
    if apps is None:
        raise HTTPException(status_code=503, detail=f"{app.name} isn’t set up on this server yet.")
    return apps, app


@router.get("", response_model=list[AppOut])
async def list_apps(request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    user_id = _user_id(x_user_id)
    apps = getattr(request.app.state, "apps", None)
    return await apps.overview(user_id) if apps is not None else [view(app) for app in APPS]


@router.post("/{app_id}/start")
async def start(app_id: str, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")) -> dict:
    user_id = _user_id(x_user_id)
    apps, app = _find(request, app_id)
    try:
        return {"url": await apps.start(user_id, app)}
    except AppError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None


@router.post("/{app_id}/finish", response_model=AppOut)
async def finish(app_id: str, body: FinishRequest, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    user_id = _user_id(x_user_id)
    apps, app = _find(request, app_id)
    try:
        return await apps.finish(user_id, app, body.code, body.state)
    except AppError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.delete("/{app_id}")
async def disconnect(app_id: str, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")) -> dict:
    user_id = _user_id(x_user_id)
    apps, app = _find(request, app_id)
    return {"revoked": await apps.disconnect(user_id, app)}
