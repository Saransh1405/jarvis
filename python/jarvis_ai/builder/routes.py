"""HTTP API for making a bot from a description."""

from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from jarvis_ai.billing.plans import PlanLimitError
from jarvis_ai.bots.models import BotUnavailable
from jarvis_ai.bots.routes import BotCreate, BotOut, RuleOut
from jarvis_ai.builder import DraftError, build, draft_bot, what_it_can
from jarvis_ai.builder.draft import MAX_QUESTIONS, MAX_ROUTINES
from jarvis_ai.llm.usage import usage_scope
from jarvis_ai.model_keys import llm_for
from jarvis_ai.policy import rules as policy_rules
from jarvis_ai.skills.routes import Instructions, Name, Schedule
from jarvis_ai.skills.service import SkillError
from jarvis_ai.user_settings.formatting import now_local_iso

router = APIRouter()


class Answer(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    question: str = Field(min_length=1, max_length=300)
    answer: str = Field(default="", max_length=500)  # empty = you choose


class DraftAsk(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    description: str = Field(min_length=3, max_length=2000)
    answers: list[Answer] = Field(default=[], max_length=MAX_QUESTIONS)


class RoutineIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: Name
    instructions: Instructions
    schedule: Schedule | None = None  # None = only when asked


class RoutineOut(RoutineIn):
    holidays: str = ""  # whose holidays the user may want to look up


class SetupOut(BaseModel):
    name: str
    job: str
    daily_limit_inr: int
    run_limit_inr: int
    rules: list[RuleOut]
    routines: list[RoutineOut]
    limits: list[str]
    setup: list[str]


class DraftOut(BaseModel):
    """One of: questions to answer first, why it can't be done, or a setup to check."""

    questions: list[str] = []
    cannot: str = ""
    instead: str = ""
    bot: SetupOut | None = None


class BuildIn(BotCreate):
    rules: dict[str, str] = {}
    routines: Annotated[list[RoutineIn], Field(max_length=MAX_ROUTINES)] = []


def _user(x_user_id: str | None) -> str:
    if not x_user_id:
        raise HTTPException(status_code=401, detail="user_id required")
    return x_user_id


@router.post("/api/v1/bots/draft", response_model=DraftOut)
async def draft(body: DraftAsk, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    """Propose a bot. Saves nothing. Counts as one message."""
    user_id, state = _user(x_user_id), request.app.state
    try:
        await state.bots.ready(user_id, None)  # the main bot does this work, within its daily limit
        ticket = await state.billing.take(user_id, "message") if state.billing is not None else None
    except BotUnavailable as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except PlanLimitError as exc:
        raise HTTPException(status_code=402, detail=str(exc)) from None
    try:
        can = await what_it_can(
            user_id, google=state.google, browsers=state.browsers, web=state.web, billing=state.billing, skills=state.skills
        )
        zone = (await state.user_settings.get(user_id)).timezone or "UTC"
        with usage_scope("bot_builder", user_id=user_id, conversation_id=None):
            llm = await llm_for(state.model_keys, user_id, state.orchestrator.llm)
            made = await draft_bot(
                llm, body.description, [(a.question, a.answer) for a in body.answers], can, now=f"{now_local_iso(zone)} ({zone})"
            )
    except Exception as exc:
        if ticket is not None:
            await state.billing.give_back(ticket)
        if isinstance(exc, DraftError):
            raise HTTPException(status_code=502, detail=str(exc)) from None
        raise
    if not made.name:
        return DraftOut(questions=made.questions, cannot=made.cannot, instead=made.instead)
    return DraftOut(
        bot=SetupOut(
            name=made.name,
            job=made.job,
            daily_limit_inr=made.daily_limit_inr,
            run_limit_inr=made.run_limit_inr,
            rules=policy_rules.view(made.rules),
            routines=[
                RoutineOut(
                    name=r.name,
                    instructions=r.instructions,
                    schedule=Schedule(days=r.days, time=r.time) if r.days else None,
                    holidays=r.holidays,
                )
                for r in made.routines
            ],
            limits=made.limits,
            setup=made.setup,
        )
    )


@router.post("/api/v1/bots/build", response_model=BotOut, status_code=201)
async def build_bot(body: BuildIn, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    """Create the bot the user checked. Its routines start switched off."""
    fields = body.model_dump()
    for routine in fields["routines"]:
        schedule = routine.pop("schedule") or {}
        routine |= {"days": schedule.get("days"), "at_time": schedule.get("time"), "skip": schedule.get("skip")}
    try:
        return await build(request.app.state.bots, request.app.state.skills, _user(x_user_id), **fields)
    except (BotUnavailable, SkillError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
