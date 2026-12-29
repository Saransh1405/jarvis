"""HTTP API for files. The contents go straight between the browser and storage."""

from datetime import datetime

from fastapi import APIRouter, Header, HTTPException, Request, Response
from pydantic import Base64Bytes, BaseModel, Field

from jarvis_ai.billing.plans import PlanLimitError
from jarvis_ai.files.look import FileError
from jarvis_ai.files.service import FINISH_SECONDS, Files
from jarvis_ai.files.storage import LocalStorage, StorageError

router = APIRouter(prefix="/api/v1/files")


class StartUpload(BaseModel):
    name: str = Field(min_length=1, max_length=500)
    mime: str = Field(max_length=100)
    size: int = Field(ge=0)


class Spoken(BaseModel):
    sound: Base64Bytes = Field(min_length=1, max_length=1_000_000)  # the gateway lets through about 780 KB


class Pin(BaseModel):
    pinned: bool


class FileOut(BaseModel):
    id: str
    name: str
    mime: str
    size: int
    pages: int
    created_at: datetime
    conversation_id: str | None = None
    made: bool = False  # by Jarvis
    from_email: bool = False
    version: int = 1
    bot_id: str | None = None
    pinned: bool = False
    ready: bool = True  # False = still being listened to: ask for /done again


class FilesOut(BaseModel):
    on: bool
    recordings: bool = False  # sound and video can be read too
    largest: int = 0
    space: int | None = None  # None = no limit
    used: int = 0
    files: list[FileOut] = []


def _user(x_user_id: str | None) -> str:
    if not x_user_id:
        raise HTTPException(status_code=401, detail="user_id required")
    return x_user_id


def _files(request: Request) -> Files:
    if request.app.state.files is None:
        raise HTTPException(status_code=503, detail="Files aren’t set up on this server yet.")
    return request.app.state.files


async def _run(call):
    try:
        return await call
    except PlanLimitError as exc:
        raise HTTPException(status_code=402, detail=str(exc)) from None
    except FileError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from None
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@router.get("", response_model=FilesOut)
async def list_files(request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    user_id = _user(x_user_id)
    if request.app.state.files is None:
        return FilesOut(on=False)
    found = await request.app.state.files.overview(user_id)
    return FilesOut(**found | {"files": [_out(f) for f in found["files"]]})


def _out(row) -> FileOut:
    return FileOut(
        id=row.id, name=row.name, mime=row.mime, size=row.size, pages=row.pages, created_at=row.created_at,
        conversation_id=row.conversation_id, made=row.source == "made", from_email=row.source == "email", version=row.version,
        bot_id=row.bot_id, pinned=row.pinned, ready=row.status == "ready",
    )


@router.post("", status_code=201)
async def start_upload(body: StartUpload, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")) -> dict:
    return await _run(_files(request).start(_user(x_user_id), body.name, body.mime, body.size))


@router.post("/spoken")
async def spoken(body: Spoken, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")) -> dict:
    """What someone says into the message box, as text. The sound isn't kept."""
    return {"text": await _run(_files(request).spoken(_user(x_user_id), body.sound, FINISH_SECONDS))}


@router.post("/{file_id}/done", response_model=FileOut)
async def finish_upload(file_id: str, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    return _out(await _run(_files(request).finish(_user(x_user_id), file_id)))


@router.put("/{file_id}/pin", response_model=FileOut)
async def pin_file(file_id: str, body: Pin, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    return _out(await _run(_files(request).pin(_user(x_user_id), file_id, body.pinned)))


@router.get("/{file_id}/link")
async def file_link(file_id: str, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")) -> dict:
    return {"url": await _run(_files(request).link(_user(x_user_id), file_id))}


@router.delete("/{file_id}", status_code=204)
async def delete_file(file_id: str, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")) -> None:
    await _run(_files(request).delete(_user(x_user_id), file_id))


# ---------- development only: what R2 does on a live server ----------

_ANY_SITE = {"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Methods": "GET, PUT", "Access-Control-Allow-Headers": "*"}


@router.api_route("/local/{token}", methods=["GET", "PUT", "OPTIONS"], include_in_schema=False)
async def local_file(token: str, request: Request) -> Response:
    storage = getattr(request.app.state.files, "storage", None)
    if not isinstance(storage, LocalStorage):
        raise HTTPException(status_code=404)
    if request.method == "OPTIONS":
        return Response(headers=_ANY_SITE)
    asked = storage.opened(token, request.method)
    if asked is None:
        return Response(status_code=403, headers=_ANY_SITE)
    key = asked["key"]
    if request.method == "PUT":
        same = all(request.headers.get(k) == v for k, v in asked["headers"].items())
        if not same or request.headers.get("content-length") != str(asked["size"]):
            return Response(status_code=403, headers=_ANY_SITE)
        await storage.write(key, asked["name"], request.headers["content-type"], await request.body())
        return Response(headers=_ANY_SITE)
    try:
        data = await storage.read(key)
    except StorageError:
        return Response(status_code=404, headers=_ANY_SITE)
    mime, shown = await storage.about(key)
    return Response(data, media_type=mime, headers=_ANY_SITE | {"Content-Disposition": shown, "X-Content-Type-Options": "nosniff"})
