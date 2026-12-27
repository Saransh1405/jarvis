"""HTTP API for the Skills screen."""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from jarvis_ai.billing.plans import PlanLimitError
from jarvis_ai.bots.models import BotUnavailable
from jarvis_ai.llm.usage import usage_scope
from jarvis_ai.model_keys import llm_for
from jarvis_ai.skills.days_off import find_days_off
from jarvis_ai.skills.models import Skill
from jarvis_ai.skills.service import SkillError, Skills
from jarvis_ai.tasks.routes import TaskOut, task_out
from jarvis_ai.user_settings.tz import resolve_zone
from jarvis_ai.web.search import WebError

router = APIRouter()

Name = Annotated[str, Field(min_length=1, max_length=80, pattern=r"^[^\r\n]+$")]
Instructions = Annotated[str, Field(min_length=1, max_length=4000)]
Steps = Annotated[list[Annotated[str, Field(min_length=1, max_length=120)]], Field(max_length=6)]


class Schedule(BaseModel):
    days: list[Annotated[int, Field(ge=0, le=6)]] = Field(min_length=1, max_length=7)  # 0 = Monday
    time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")  # the user's time zone
    skip: list[Annotated[str, Field(pattern=r"^\d{4}-\d\d-\d\d( .{1,69})?$")]] = Field(default=[], max_length=100)


class EmailTrigger(BaseModel):
    """An email arrives. Any of the senders, and any of the subjects, and any of the words."""

    model_config = ConfigDict(populate_by_name=True)

    kind: Literal["email"] = "email"
    senders: list[Annotated[str, Field(max_length=200)]] = Field(default=[], alias="from", max_length=20)  # addresses or domains
    subject: list[Annotated[str, Field(max_length=80)]] = Field(default=[], max_length=10)
    words: list[Annotated[str, Field(max_length=80)]] = Field(default=[], max_length=10)


class PageTrigger(BaseModel):
    """A web page changes. new = something not seen on it before, with any of the words. drop = a lower price, or one of at most `below`."""

    kind: Literal["page"]
    url: str = Field(max_length=2000)
    watch: Literal["new", "price", "drop"] = "new"
    words: list[Annotated[str, Field(max_length=80)]] = Field(default=[], max_length=10)
    below: float | None = Field(default=None, gt=0, lt=1e12)


Trigger = PageTrigger | EmailTrigger  # what starts it instead of the clock


class SkillCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: Name
    instructions: Instructions
    steps: Steps = []
    bot_id: str | None = Field(default=None, max_length=100)
    schedule: Schedule | None = None
    trigger: Trigger | None = None  # or a schedule, not both


class SkillPatch(BaseModel):
    """Only the fields sent are changed. schedule and trigger may be null, meaning only when asked."""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: Name = "-"
    instructions: Instructions = "-"
    steps: Steps = []
    schedule: Schedule | None = None
    trigger: Trigger | None = None
    paused: bool = False


class SkillOut(BaseModel):
    id: str
    bot_id: str | None
    name: str
    instructions: str
    steps: list[str]
    schedule: Schedule | None
    trigger: Trigger | None
    trigger_now: str | None  # such as the price it saw last
    paused: bool
    next_run_at: datetime | None
    last_run_at: datetime | None
    last_task_id: str | None
    last_error: str | None
    runs: int


def _out(s: Skill) -> SkillOut:
    return SkillOut(
        **{name: getattr(s, name) for name in SkillOut.model_fields if name != "schedule"},
        schedule=Schedule(days=s.days, time=s.at_time, skip=s.skip) if s.is_scheduled else None,
    )


def _user(x_user_id: str | None) -> str:
    if not x_user_id:
        raise HTTPException(status_code=401, detail="user_id required")
    return x_user_id


def _skills(request: Request) -> Skills:
    return request.app.state.skills


async def _run(call):
    try:
        return await call
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except PlanLimitError as exc:
        raise HTTPException(status_code=402, detail=str(exc)) from None
    except (SkillError, BotUnavailable) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


def _fields(body: BaseModel, **options) -> dict:
    fields = body.model_dump(by_alias=True, **options)
    if "schedule" in fields:
        schedule = fields.pop("schedule") or {}
        fields |= {"days": schedule.get("days"), "at_time": schedule.get("time"), "skip": schedule.get("skip") or []}
    if getattr(body, "trigger", None) is not None:
        fields["trigger"] = body.trigger.model_dump(by_alias=True)  # whole, also when only part of it was sent
    return fields


@router.get("/api/v1/skills", response_model=list[SkillOut])
async def list_skills(request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    return [_out(s) for s in await _skills(request).list(_user(x_user_id))]


@router.post("/api/v1/skills", response_model=SkillOut, status_code=201)
async def create_skill(
    body: SkillCreate, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")
):
    fields = _fields(body)
    return _out(await _run(_skills(request).create(_user(x_user_id), fields.pop("bot_id"), **fields)))


class DaysOffAsk(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    about: str = Field(min_length=2, max_length=100)


class DaysOffOut(BaseModel):
    days: list[str]
    url: str


@router.post("/api/v1/skills/days-off", response_model=DaysOffOut)
async def look_up_days_off(
    body: DaysOffAsk, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")
):
    """A list of holidays to approve. Saves nothing. Counts as one search."""
    user_id, state = _user(x_user_id), request.app.state
    if state.web is None:
        raise HTTPException(status_code=409, detail="Web search isn’t set up, so add the days yourself.")
    await _run(state.bots.ready(user_id, None))
    ticket = await _run(state.billing.take(user_id, "search")) if state.billing is not None else None
    zone = resolve_zone((await state.user_settings.get(user_id)).timezone or "UTC")
    try:
        with usage_scope("days_off", user_id=user_id, conversation_id=None):
            llm = await llm_for(state.model_keys, user_id, state.orchestrator.llm)
            return await find_days_off(state.web, llm, user_id, body.about, datetime.now(zone).date())
    except Exception as exc:
        if ticket is not None:
            await state.billing.give_back(ticket)
        if isinstance(exc, WebError):
            raise HTTPException(status_code=502, detail=str(exc)) from None
        raise


@router.patch("/api/v1/skills/{skill_id}", response_model=SkillOut)
async def update_skill(
    skill_id: str, body: SkillPatch, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")
):
    return _out(await _run(_skills(request).update(_user(x_user_id), skill_id, **_fields(body, exclude_unset=True))))


@router.delete("/api/v1/skills/{skill_id}", status_code=204)
async def delete_skill(skill_id: str, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    await _run(_skills(request).delete(_user(x_user_id), skill_id))


@router.post("/api/v1/skills/{skill_id}/run", response_model=TaskOut, status_code=201)
async def run_skill(skill_id: str, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    return task_out(await _run(_skills(request).run(_user(x_user_id), skill_id)))
