"""HTTP API for the Skills screen."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from jarvis_ai.billing.plans import PlanLimitError
from jarvis_ai.bots.models import BotUnavailable
from jarvis_ai.skills.models import Skill
from jarvis_ai.skills.service import SkillError, Skills
from jarvis_ai.tasks.routes import TaskOut, task_out

router = APIRouter()

Name = Annotated[str, Field(min_length=1, max_length=80, pattern=r"^[^\r\n]+$")]
Instructions = Annotated[str, Field(min_length=1, max_length=4000)]
Steps = Annotated[list[Annotated[str, Field(min_length=1, max_length=120)]], Field(max_length=6)]


class Schedule(BaseModel):
    days: list[Annotated[int, Field(ge=0, le=6)]] = Field(min_length=1, max_length=7)  # 0 = Monday
    time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")  # the user's time zone


class SkillCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: Name
    instructions: Instructions
    steps: Steps = []
    bot_id: str | None = Field(default=None, max_length=100)
    schedule: Schedule | None = None


class SkillPatch(BaseModel):
    """Only the fields sent are changed. schedule may be null, meaning only when asked."""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: Name = "-"
    instructions: Instructions = "-"
    steps: Steps = []
    schedule: Schedule | None = None
    paused: bool = False


class SkillOut(BaseModel):
    id: str
    bot_id: str | None
    name: str
    instructions: str
    steps: list[str]
    schedule: Schedule | None
    paused: bool
    next_run_at: datetime | None
    last_run_at: datetime | None
    last_task_id: str | None
    last_error: str | None
    runs: int


def _out(s: Skill) -> SkillOut:
    return SkillOut(
        **{name: getattr(s, name) for name in SkillOut.model_fields if name != "schedule"},
        schedule=Schedule(days=s.days, time=s.at_time) if s.is_routine else None,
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
    fields = body.model_dump(**options)
    if "schedule" in fields:
        schedule = fields.pop("schedule") or {}
        fields |= {"days": schedule.get("days"), "at_time": schedule.get("time")}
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
