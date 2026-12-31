"""HTTP API for group chats. Messages go through /chat/stream like in any chat."""

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, Field

from jarvis_ai.groups.service import GroupError, Groups

router = APIRouter()


class GroupOut(BaseModel):
    id: str
    title: str
    bot_ids: list[str]
    created_at: str
    updated_at: str


class GroupCreate(BaseModel):
    bot_ids: list[str] = Field(max_length=20)
    name: str = Field(default="", max_length=200)


class GroupPatch(BaseModel):
    """Only the fields sent are changed."""

    bot_ids: list[str] | None = Field(default=None, max_length=20)
    name: str | None = Field(default=None, max_length=200)


def _groups(request: Request) -> Groups:
    groups = getattr(request.app.state, "groups", None)
    if groups is None:
        raise HTTPException(status_code=503, detail="Group chats need a database, and this server has none.")
    return groups


def _user(x_user_id: str | None) -> str:
    if not x_user_id:
        raise HTTPException(status_code=401, detail="user_id required")
    return x_user_id


async def _run(call):
    try:
        return await call
    except LookupError:
        raise HTTPException(status_code=404, detail="This group chat doesn’t exist any more.") from None
    except GroupError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.get("/api/v1/groups", response_model=list[GroupOut])
async def list_groups(request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    return await _groups(request).list(_user(x_user_id))


@router.post("/api/v1/groups", response_model=GroupOut, status_code=201)
async def create_group(body: GroupCreate, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    return await _run(_groups(request).create(_user(x_user_id), body.bot_ids, body.name))


@router.patch("/api/v1/groups/{group_id}", response_model=GroupOut)
async def update_group(group_id: str, body: GroupPatch, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    return await _run(_groups(request).update(_user(x_user_id), group_id, name=body.name, bot_ids=body.bot_ids))


@router.delete("/api/v1/groups/{group_id}", status_code=204)
async def delete_group(group_id: str, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    await _run(_groups(request).delete(_user(x_user_id), group_id))
