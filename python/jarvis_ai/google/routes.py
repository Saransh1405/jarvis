"""HTTP API for connecting and disconnecting a user's Google account."""

from typing import Literal

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, Field

from jarvis_ai.google.service import GoogleError, GoogleService

router = APIRouter(prefix="/api/v1/connections/google")

NOT_CONFIGURED = {
    "configured": False,
    "status": None,
    "email": None,
    "calendar": False,
    "gmail": False,
    "gmail_send": False,
}


class StartRequest(BaseModel):
    service: Literal["calendar", "gmail"]


class FinishRequest(BaseModel):
    code: str = Field(..., min_length=1, max_length=2048)
    state: str = Field(..., min_length=1, max_length=256)


def _user_id(x_user_id: str | None) -> str:
    if not x_user_id:
        raise HTTPException(status_code=401, detail="user_id required")
    return x_user_id


def _google(request: Request) -> GoogleService:
    google = getattr(request.app.state, "google", None)
    if google is None:
        raise HTTPException(status_code=503, detail="Google isn’t set up on this server yet.")
    return google


@router.get("")
async def google_status(
    request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")
) -> dict:
    user_id = _user_id(x_user_id)
    google = getattr(request.app.state, "google", None)
    return NOT_CONFIGURED if google is None else await google.status(user_id)


@router.post("/start")
async def google_start(
    body: StartRequest,
    request: Request,
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
) -> dict:
    user_id = _user_id(x_user_id)
    return {"url": await _google(request).start(user_id, body.service)}


@router.post("/finish")
async def google_finish(
    body: FinishRequest,
    request: Request,
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
) -> dict:
    user_id = _user_id(x_user_id)
    try:
        return await _google(request).finish(user_id, body.code, body.state)
    except GoogleError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.delete("")
async def google_disconnect(
    request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")
) -> dict:
    user_id = _user_id(x_user_id)
    return {"revoked": await _google(request).disconnect(user_id)}
