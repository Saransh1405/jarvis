"""HTTP API for the Bots screen."""

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from jarvis_ai.bots.models import BotUnavailable
from jarvis_ai.bots.service import DEFAULT_LIMIT_INR, Bots

router = APIRouter()

_COLOR = r"^#[0-9a-fA-F]{6}$"


class RuleOut(BaseModel):
    id: str
    label: str
    choice: str
    locked: bool
    warning: str


class BotOut(BaseModel):
    id: str
    name: str
    job: str
    color: str
    is_main: bool
    paused: bool
    daily_limit_inr: int | None
    run_limit_inr: int
    spent_today_inr: float
    unpriced_calls: int
    rules: list[RuleOut]


class BotCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=40)
    job: str = Field(default="", max_length=500)
    color: str = Field(default="#6a4ce2", pattern=_COLOR)
    daily_limit_inr: int | None = Field(default=DEFAULT_LIMIT_INR, ge=1, le=100_000)
    run_limit_inr: int = Field(default=10, ge=1, le=10_000)


class BotPatch(BaseModel):
    """Only the fields sent are changed. daily_limit_inr may be null, meaning no limit."""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(default="", min_length=1, max_length=40)
    job: str = Field(default="", max_length=500)
    color: str = Field(default="", pattern=_COLOR)
    paused: bool = False
    rules: dict[str, str] = {}  # only the ones to change, e.g. {"send_email": "allow"}
    daily_limit_inr: int | None = Field(default=None, ge=1, le=100_000)
    run_limit_inr: int = Field(default=10, ge=1, le=10_000)


def _user(x_user_id: str | None) -> str:
    if not x_user_id:
        raise HTTPException(status_code=401, detail="user_id required")
    return x_user_id


async def scope_for(request: Request, user_id: str | None, bot_id: str | None) -> str | None:
    """Turn a bot id from a request into what its chats, memories and tasks are filed under."""
    if not bot_id:
        return None
    bots: Bots | None = getattr(request.app.state, "bots", None)
    try:
        if bots is None or not user_id:
            raise LookupError
        return (await bots.resolve(user_id, bot_id)).scope
    except LookupError:
        raise HTTPException(status_code=404, detail="bot not found") from None


async def _run(call):
    try:
        return await call
    except LookupError:
        raise HTTPException(status_code=404, detail="bot not found") from None
    except BotUnavailable as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.get("/api/v1/bots", response_model=list[BotOut])
async def list_bots(request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    return await request.app.state.bots.overview(_user(x_user_id))


@router.post("/api/v1/bots", response_model=BotOut, status_code=201)
async def create_bot(
    body: BotCreate, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")
):
    return await _run(request.app.state.bots.create(_user(x_user_id), **body.model_dump()))


@router.patch("/api/v1/bots/{bot_id}", response_model=BotOut)
async def update_bot(
    bot_id: str, body: BotPatch, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")
):
    return await _run(request.app.state.bots.update(_user(x_user_id), bot_id, **body.model_dump(exclude_unset=True)))


@router.delete("/api/v1/bots/{bot_id}", status_code=204)
async def delete_bot(bot_id: str, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    await _run(request.app.state.bots.delete(_user(x_user_id), bot_id))
