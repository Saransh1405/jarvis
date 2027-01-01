"""HTTP API for connecting and disconnecting a user's Google account."""

import re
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


files_router = APIRouter(prefix="/api/v1/connections/google-files")

NO_FILES = {"configured": False, "status": None, "files": []}
_FILE_ID = r"^[A-Za-z0-9_-]{1,200}$"


class PickedRequest(FinishRequest):
    file_ids: list[str] = Field(default_factory=list, max_length=200)


class BotsRequest(BaseModel):
    bots: list[str] = Field(..., max_length=100)


def _drive(request: Request):
    drive = getattr(request.app.state, "drive", None)
    if drive is None:
        raise HTTPException(status_code=503, detail="Google files aren’t set up on this server yet.")
    return drive


@files_router.get("")
async def files_status(request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")) -> dict:
    user_id = _user_id(x_user_id)
    drive = getattr(request.app.state, "drive", None)
    return NO_FILES if drive is None else await drive.status(user_id)


@files_router.post("/start")
async def files_start(request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")) -> dict:
    user_id = _user_id(x_user_id)
    return {"url": await _drive(request).pick(user_id)}


@files_router.post("/finish")
async def files_finish(
    body: PickedRequest, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")
) -> dict:
    user_id = _user_id(x_user_id)
    if not all(re.fullmatch(_FILE_ID, i) for i in body.file_ids):
        raise HTTPException(status_code=400, detail="Those aren’t Google file ids.")
    try:
        return await _drive(request).picked(user_id, body.code, body.state, body.file_ids)
    except GoogleError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@files_router.patch("/{file_id}")
async def files_bots(
    file_id: str, body: BotsRequest, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")
) -> dict:
    user_id = _user_id(x_user_id)
    if not await _drive(request).set_bots(user_id, file_id, body.bots):
        raise HTTPException(status_code=404, detail="That file isn’t in your list.")
    return await _drive(request).status(user_id)


@files_router.delete("/{file_id}")
async def files_remove(file_id: str, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")) -> dict:
    user_id = _user_id(x_user_id)
    if not await _drive(request).remove(user_id, file_id):
        raise HTTPException(status_code=404, detail="That file isn’t in your list.")
    return await _drive(request).status(user_id)


@files_router.delete("")
async def files_disconnect(request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")) -> dict:
    user_id = _user_id(x_user_id)
    return {"revoked": await _drive(request).disconnect(user_id)}
