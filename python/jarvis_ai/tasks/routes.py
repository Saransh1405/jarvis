"""HTTP API for background tasks."""

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, computed_field

from jarvis_ai.actions.edit import editable
from jarvis_ai.apps.catalog import ask_words
from jarvis_ai.billing.plans import PlanLimitError
from jarvis_ai.bots import BotUnavailable
from jarvis_ai.tasks.runner import FILES_LABEL, REPORTS_LABEL
from jarvis_ai.tasks.handover import TEAM_LABEL
from jarvis_ai.tasks.models import FINAL_STATUSES, Task, TaskStep
from jarvis_ai.tools.outside import inside
from jarvis_ai.tasks.service import TaskConflict, TaskService

router = APIRouter()

STREAM_POLL_SECONDS = 1.0
OUTPUT_SHOWN = 4_000  # characters; a step can hold a whole web page
STREAM_MAX_SECONDS = 15 * 60


class CreateTaskRequest(BaseModel):
    request: str = Field(..., min_length=1, max_length=4000)
    bot_id: str | None = Field(default=None, max_length=100)


class StepOut(BaseModel):
    id: str
    idx: int
    name: str
    model_tier: str
    tool: str | None = None
    status: str
    output: str | None = None
    calls: int
    input_tokens: int
    output_tokens: int
    tokens: int
    cost_usd: float | None = None
    started_at: str | None = None
    finished_at: str | None = None


class TaskAsk(BaseModel):
    action_id: str
    tool_name: str
    arguments: dict[str, Any]
    reason: str = ""  # why this is asked although the bot may do it by itself

    @computed_field  # how to ask, for tools of connected apps
    def words(self) -> dict[str, str] | None:
        return ask_words(self.tool_name)

    @computed_field  # the arguments whose text the user may rewrite
    def editable(self) -> list[str]:
        return editable(self.tool_name, self.arguments)


class NoteIn(BaseModel):
    text: str = Field(..., min_length=1, max_length=1000, pattern=r"\S")


class Pin(BaseModel):
    pinned: bool


class NoteOut(BaseModel):
    text: str
    at: str
    read: bool  # the task has taken it in


class Watching(BaseModel):
    senders: list[str]
    until: str


class GoalOut(BaseModel):
    done_when: list[str]
    limit_inr: float
    stopped: str | None = None  # budget | actions | stuck


class HelperOut(BaseModel):
    """A task that another bot did for this one."""

    id: str
    title: str
    bot_id: str | None
    status: str
    cost_usd: float | None = None


class TaskOut(BaseModel):
    id: str
    title: str
    request: str
    status: str
    bot_id: str | None = None
    source: str
    skill_id: str | None = None
    input: str | None = None  # what started it, such as the email
    result: str | None = None
    error: str | None = None
    sources: list[str]
    tokens: int
    cost_usd: float | None = None
    steps: list[StepOut]
    pending_action: TaskAsk | None = None
    goal: GoalOut | None = None  # open-ended tasks only
    watching: Watching | None = None  # whose email it is waiting for
    notes: list[NoteOut] = []  # what the user added while it was going
    parent_id: str | None = None  # the task of the bot that gave it this work
    helpers: list[HelperOut] = []  # the work it gave to other bots. cost_usd above has theirs in it
    pinned: bool = False  # what it wrote, on the Files screen
    files: list[dict[str, Any]] = []  # what it made: {id, name, mime, pages}
    reports: list[dict[str, str]] = []  # the live reports it was the last to change: {id, name, url}
    created_at: str
    updated_at: str
    started_at: str | None = None
    finished_at: str | None = None


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _step_out(step: TaskStep) -> StepOut:
    return StepOut(
        id=step.id,
        idx=step.idx,
        name=step.name,
        model_tier=step.model_tier,
        tool=step.tool,
        status=step.status,
        output=step.output[:OUTPUT_SHOWN] if step.output else step.output,
        calls=step.calls,
        input_tokens=step.input_tokens,
        output_tokens=step.output_tokens,
        tokens=step.tokens,
        cost_usd=float(step.cost_usd) if step.cost_usd is not None else None,
        started_at=_iso(step.started_at),
        finished_at=_iso(step.finished_at),
    )


def task_out(task: Task) -> TaskOut:
    waiting = task.waiting_step() if task.status == "waiting" else None
    ask = TaskAsk(**waiting.ask) if waiting is not None and waiting.ask else None
    asleep = task.waiting_step() if task.status == "watching" else None
    watching = (
        Watching(senders=asleep.ask["arguments"]["from"], until=asleep.ask["until"])
        if asleep is not None and asleep.ask and "until" in asleep.ask
        else None
    )
    cost = task.cost_usd
    return TaskOut(
        id=task.id,
        title=task.title,
        request=task.request,
        status=task.status,
        bot_id=task.bot_id,
        source=task.source,
        skill_id=task.skill_id,
        input=inside(task.input) if task.input else None,
        result=task.result,
        error=task.error,
        sources=task.sources,
        tokens=task.tokens,
        cost_usd=float(cost) if cost is not None else None,
        steps=[_step_out(s) for s in task.steps],
        pending_action=ask,
        watching=watching,
        notes=[NoteOut(**n, read=i < task.notes_read) for i, n in enumerate(task.notes)],
        goal=GoalOut(**{k: task.goal[k] for k in GoalOut.model_fields}) if task.goal else None,
        parent_id=task.parent_id,
        pinned=task.pinned,
        created_at=_iso(task.created_at) or "",
        updated_at=_iso(task.updated_at) or "",
        started_at=_iso(task.started_at),
        finished_at=_iso(task.finished_at),
    )


async def _shown(request: Request, user_id: str, tasks: list[Task]) -> list[TaskOut]:
    """With the files and reports they made, and the work they gave to other bots."""
    files = getattr(request.app.state, "files", None)
    makers = [t.id for t in tasks if FILES_LABEL in t.sources]
    found = await files.for_tasks(user_id, makers) if files is not None and makers else {}
    reports = getattr(request.app.state, "reports", None)
    writers = [t.id for t in tasks if REPORTS_LABEL in t.sources]
    wrote = await reports.for_tasks(user_id, writers) if reports is not None and writers else {}
    givers = [t.id for t in tasks if TEAM_LABEL in t.sources]
    helpers: dict[str | None, list[HelperOut]] = {}
    for c in await _service(request).store.children(user_id, givers) if givers else []:
        cost = float(c.cost_usd) if c.cost_usd is not None else None
        helpers.setdefault(c.parent_id, []).append(HelperOut(id=c.id, title=c.title, bot_id=c.bot_id, status=c.status, cost_usd=cost))
    return [
        task_out(t).model_copy(update={"files": found.get(t.id, []), "reports": wrote.get(t.id, []), "helpers": helpers.get(t.id, [])})
        for t in tasks
    ]


def _service(request: Request) -> TaskService:
    service = getattr(request.app.state, "tasks", None)
    if service is None:
        raise HTTPException(status_code=503, detail="tasks are not configured")
    return service


def _user(request: Request, x_user_id: str | None) -> str:
    if getattr(request.app.state, "db_pool", None) is not None and not x_user_id:
        raise HTTPException(status_code=401, detail="user_id required")
    return x_user_id or ""


async def _get_or_404(service: TaskService, user_id: str, task_id: str) -> Task:
    task = await service.get(user_id, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="task not found")
    return task


@router.post("/api/v1/tasks", response_model=TaskOut, status_code=201)
async def create_task(
    body: CreateTaskRequest,
    request: Request,
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
) -> TaskOut:
    user_id = _user(request, x_user_id)
    if not body.request.strip():
        raise HTTPException(status_code=422, detail="request is empty")
    try:
        task = await _service(request).create(user_id, body.request, bot_id=body.bot_id)
    except PlanLimitError as exc:
        raise HTTPException(status_code=402, detail=str(exc)) from None
    except LookupError:
        raise HTTPException(status_code=404, detail="bot not found") from None
    except BotUnavailable as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    return (await _shown(request, user_id, [task]))[0]


@router.get("/api/v1/tasks", response_model=list[TaskOut])
async def list_tasks(
    request: Request,
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
    status: str | None = Query(default=None, pattern="^(queued|running|waiting|watching|done|failed|cancelled)$"),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[TaskOut]:
    user_id = _user(request, x_user_id)
    rows = await _service(request).list(user_id, status=status, limit=limit, pinned_too=True)
    return await _shown(request, user_id, rows)


@router.get("/api/v1/tasks/{task_id}", response_model=TaskOut)
async def get_task(
    task_id: str,
    request: Request,
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
) -> TaskOut:
    user_id = _user(request, x_user_id)
    return (await _shown(request, user_id, [await _get_or_404(_service(request), user_id, task_id)]))[0]


@router.post("/api/v1/tasks/{task_id}/cancel", response_model=TaskOut)
async def cancel_task(
    task_id: str,
    request: Request,
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
) -> TaskOut:
    user_id = _user(request, x_user_id)
    try:
        return (await _shown(request, user_id, [await _service(request).cancel(user_id, task_id)]))[0]
    except LookupError:
        raise HTTPException(status_code=404, detail="task not found") from None
    except TaskConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


@router.put("/api/v1/tasks/{task_id}/pin", response_model=TaskOut)
async def pin_task(
    task_id: str,
    body: Pin,
    request: Request,
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
) -> TaskOut:
    """Keep what it wrote at the top of Files."""
    user_id = _user(request, x_user_id)
    try:
        return (await _shown(request, user_id, [await _service(request).pin(user_id, task_id, body.pinned)]))[0]
    except LookupError:
        raise HTTPException(status_code=404, detail="task not found") from None


@router.post("/api/v1/tasks/{task_id}/notes", response_model=TaskOut)
async def add_note(
    task_id: str,
    body: NoteIn,
    request: Request,
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
) -> TaskOut:
    """Change or add something while the task is going."""
    user_id = _user(request, x_user_id)
    try:
        return (await _shown(request, user_id, [await _service(request).add_note(user_id, task_id, body.text)]))[0]
    except LookupError:
        raise HTTPException(status_code=404, detail="task not found") from None
    except TaskConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


@router.post("/api/v1/tasks/{task_id}/retry", response_model=TaskOut)
async def retry_task(
    task_id: str,
    request: Request,
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
) -> TaskOut:
    user_id = _user(request, x_user_id)
    try:
        return (await _shown(request, user_id, [await _service(request).retry(user_id, task_id)]))[0]
    except PlanLimitError as exc:
        raise HTTPException(status_code=402, detail=str(exc)) from None
    except BotUnavailable as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except LookupError:
        raise HTTPException(status_code=404, detail="task not found") from None
    except TaskConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


@router.get("/api/v1/tasks/{task_id}/stream")
async def stream_task(
    task_id: str,
    request: Request,
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
) -> StreamingResponse:
    """Server-sent events: the whole task each time it changes, until it finishes or waits."""
    user_id = _user(request, x_user_id)
    service = _service(request)
    await _get_or_404(service, user_id, task_id)

    async def events() -> AsyncIterator[str]:
        last = ""
        waited = 0.0
        while waited <= STREAM_MAX_SECONDS:
            task = await service.get(user_id, task_id)
            if task is None:
                yield f"data: {json.dumps({'type': 'error', 'error': 'task not found'})}\n\n"
                return
            snapshot = (await _shown(request, user_id, [task]))[0].model_dump_json()
            if snapshot != last:
                last = snapshot
                yield f'data: {{"type": "task", "task": {snapshot}}}\n\n'
            if task.status in FINAL_STATUSES or task.status in ("waiting", "watching"):
                yield f"data: {json.dumps({'type': 'end', 'status': task.status})}\n\n"
                return
            if await request.is_disconnected():
                return
            await asyncio.sleep(STREAM_POLL_SECONDS)
            waited += STREAM_POLL_SECONDS

    return StreamingResponse(events(), media_type="text/event-stream")
