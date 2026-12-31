"""HTTP API for making a bot from a description."""

from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from jarvis_ai.billing.plans import PlanLimitError
from jarvis_ai.bots.models import BotUnavailable
from jarvis_ai.bots.routes import BotCreate, BotOut, RuleOut
from jarvis_ai.builder import Draft, DraftError, build, draft_bot, fill, improve, offered, what_it_can
from jarvis_ai.builder.draft import MAX_QUESTIONS, MAX_ROUTINES
from jarvis_ai.builder.templates import MAX_ANSWER
from jarvis_ai.llm.usage import usage_scope
from jarvis_ai.model_keys import llm_for
from jarvis_ai.policy import rules as policy_rules
from jarvis_ai.skills.routes import Instructions, Name, Schedule, Steps, Trigger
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
    schedule: Schedule | None = None
    trigger: Trigger | None = None  # neither = only when asked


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


@asynccontextmanager
async def one_message(state, user_id: str, bot_id: str | None, what: str = "bot_builder"):
    """The user's model, for work that counts as one message of this bot. A failure gives the message back."""
    try:
        bot = await state.bots.ready(user_id, bot_id)
        ticket = await state.billing.take(user_id, "message") if state.billing is not None else None
    except BotUnavailable as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except PlanLimitError as exc:
        raise HTTPException(status_code=402, detail=str(exc)) from None
    try:
        with usage_scope(what, user_id=user_id, conversation_id=None, bot_id=bot.scope):
            yield await llm_for(state.model_keys, user_id, state.orchestrator.llm)
    except Exception as exc:
        if ticket is not None:
            await state.billing.give_back(ticket)
        if isinstance(exc, DraftError):
            raise HTTPException(status_code=502, detail=str(exc)) from None
        raise


def _setup(made: Draft) -> SetupOut:
    return SetupOut(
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
                trigger=r.trigger,
                holidays=r.holidays,
            )
            for r in made.routines
        ],
        limits=made.limits,
        setup=made.setup,
    )


async def _can(state, user_id: str):
    return await what_it_can(
        user_id, google=state.google, browsers=state.browsers, web=state.web, billing=state.billing, skills=state.skills, apps=state.apps,
    )


@router.post("/api/v1/bots/draft", response_model=DraftOut)
async def draft(body: DraftAsk, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    """Propose a bot. Saves nothing. Counts as one message."""
    user_id, state = _user(x_user_id), request.app.state
    async with one_message(state, user_id, None) as llm:  # the main bot does this work, within its daily limit
        can = await _can(state, user_id)
        zone = (await state.user_settings.get(user_id)).timezone or "UTC"
        made = await draft_bot(
            llm, body.description, [(a.question, a.answer) for a in body.answers], can, now=f"{now_local_iso(zone)} ({zone})"
        )
    if not made.name:
        return DraftOut(questions=made.questions, cannot=made.cannot, instead=made.instead)
    return DraftOut(bot=_setup(made))


class QuestionOut(BaseModel):
    text: str
    example: str


class TemplateOut(BaseModel):
    id: str
    name: str
    about: str
    questions: list[QuestionOut]


class TemplateAsk(BaseModel):
    answers: list[Annotated[str, Field(max_length=MAX_ANSWER)]] = Field(default=[], max_length=MAX_QUESTIONS)  # in the order of the questions


@router.get("/api/v1/bots/templates", response_model=list[TemplateOut])
async def templates(request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    _user(x_user_id)
    apps = request.app.state.apps
    return [
        TemplateOut(id=t.id, name=t.name, about=t.about, questions=[QuestionOut(text=q.text, example=q.example) for q in t.questions])
        for t in offered(apps.apps if apps is not None else ())
    ]


@router.post("/api/v1/bots/templates/{template_id}", response_model=SetupOut)
async def open_template(template_id: str, body: TemplateAsk, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    """A ready-made setup to check. Saves nothing, and costs nothing because no model is asked."""
    user_id, state = _user(x_user_id), request.app.state
    can = await _can(state, user_id)
    template = next((t for t in offered(can.apps) if t.id == template_id), None)
    if template is None:
        raise HTTPException(status_code=404, detail="That template isn’t available any more.")
    return _setup(fill(template, body.answers, can))


@router.post("/api/v1/bots/build", response_model=BotOut, status_code=201)
async def build_bot(body: BuildIn, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    """Create the bot the user checked. Its routines start switched off."""
    fields = body.model_dump(by_alias=True)
    for routine in fields["routines"]:
        schedule = routine.pop("schedule") or {}
        routine |= {"days": schedule.get("days"), "at_time": schedule.get("time"), "skip": schedule.get("skip")}
    try:
        return await build(request.app.state.bots, request.app.state.skills, _user(x_user_id), **fields)
    except (BotUnavailable, SkillError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


class Feedback(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    feedback: str = Field(min_length=2, max_length=1000)


class ImprovedOut(BaseModel):
    instructions: Instructions
    steps: Steps
    note: str  # what changing the instructions can't do


@router.post("/api/v1/skills/{skill_id}/improve", response_model=ImprovedOut)
async def improve_skill(
    skill_id: str, body: Feedback, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")
):
    """Propose better instructions from what the user said about the last result. Saves nothing. Counts as one message."""
    user_id, state = _user(x_user_id), request.app.state
    skill = next((s for s in await state.skills.list(user_id) if s.id == skill_id), None)
    if skill is None:
        raise HTTPException(status_code=404, detail="skill not found")
    last = await state.tasks.get(user_id, skill.last_task_id) if skill.last_task_id else None
    async with one_message(state, user_id, skill.bot_id) as llm:
        bot = await state.bots.resolve(user_id, skill.bot_id)
        made = await improve(
            llm,
            instructions=skill.instructions,
            steps=skill.steps,
            feedback=body.feedback,
            result=(last.result or "") if last is not None else "",
            rules=bot.rules,
            apps=state.apps.apps if state.apps is not None else (),
        )
    return ImprovedOut(instructions=made.instructions, steps=made.steps, note=made.note)
