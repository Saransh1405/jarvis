import json
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import asyncpg
from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from jarvis_ai.actions.edit import EditError, editable
from jarvis_ai.actions.memory import InMemoryPendingActionsStore
from jarvis_ai.actions.repository import PendingActionsRepository
from jarvis_ai.apps import build_apps, build_own_apps
from jarvis_ai.apps.catalog import ask_words
from jarvis_ai.apps.own_routes import router as own_apps_router
from jarvis_ai.apps.routes import router as apps_router
from jarvis_ai.billing import build_billing
from jarvis_ai.browser import build_browsers
from jarvis_ai.browser.routes import router as browser_router
from jarvis_ai.billing.routes import router as billing_router
from jarvis_ai.bots import build_bots
from jarvis_ai.builder import BotChat
from jarvis_ai.builder.routes import router as builder_router
from jarvis_ai.files import build_files, build_recordings
from jarvis_ai.images import build_images
from jarvis_ai.videos import build_videos
from jarvis_ai.files.service import MAX_ATTACHED
from jarvis_ai.files.routes import router as files_router
from jarvis_ai.reports import build_reports
from jarvis_ai.reports.routes import router as reports_router
from jarvis_ai.findings import findings_store
from jarvis_ai.findings.routes import router as findings_router
from jarvis_ai.groups import Groups
from jarvis_ai.groups.routes import router as groups_router
from jarvis_ai.skills import Skills, skills_store
from jarvis_ai.skills.routes import router as skills_router
from jarvis_ai.suggestions import suggestions_store
from jarvis_ai.suggestions.routes import router as suggestions_router
from jarvis_ai.suggestions.service import Suggestions
from jarvis_ai.bots.routes import router as bots_router, scope_for
from jarvis_ai.channels.routes import router as channel_router
from jarvis_ai.channels.service import TelegramService
from jarvis_ai.config.settings import Settings
from jarvis_ai.delivery import build_delivery_stack
from jarvis_ai.conversations import ConversationsRepository, InMemoryConversationsStore
from jarvis_ai.db import create_pool, run_migrations
from jarvis_ai.google import build_drive, build_google
from jarvis_ai.google.routes import files_router as google_files_router
from jarvis_ai.google.routes import router as google_router
from jarvis_ai.model_keys import build_model_keys
from jarvis_ai.model_keys.routes import router as model_keys_router
from jarvis_ai.memory.embeddings import build_embedder
from jarvis_ai.memory.routes import router as memory_router
from jarvis_ai.observability.usage_routes import router as usage_router
from jarvis_ai.reminders.routes import router as reminders_router
from jarvis_ai.tasks import (
    InlineDispatcher,
    InMemoryTasksStore,
    JobDispatcher,
    TaskConflict,
    TaskService,
    build_task_runner,
)
from jarvis_ai.tasks.repository import TasksRepository
from jarvis_ai.tasks.routes import router as tasks_router
from jarvis_ai.memory.store import InMemoryMemoryStore, PostgresMemoryStore
from jarvis_ai.notes.memory import InMemoryNotesStore
from jarvis_ai.notes.repository import NotesRepository
from jarvis_ai.observability.tool_log import NoOpToolCallLogger, ToolCallLogger
from jarvis_ai.observability.usage_meter import PostgresUsageMeter
from jarvis_ai.jobs.memory import InMemoryJobQueue
from jarvis_ai.orchestrator.orchestrator import Orchestrator
from jarvis_ai.reminders.memory import InMemoryRemindersStore
from jarvis_ai.reminders.repository import RemindersRepository
from jarvis_ai.user_settings import InMemoryUserSettingsStore, UserSettingsRepository
from jarvis_ai.vault import build_vault
from jarvis_ai.vault.routes import router as vault_router
from jarvis_ai.web import build_web

settings = Settings()


def _configure_logging() -> None:
    level_name = os.environ.get("LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(levelname)s %(name)s %(message)s",
        force=True,
    )
    logging.getLogger("jarvis_ai").setLevel(level)
    # httpx logs full URLs at INFO, which would include Gmail searches and the Telegram token.
    logging.getLogger("httpx").setLevel(logging.WARNING)


_configure_logging()


@asynccontextmanager
async def lifespan(app: FastAPI):
    pool: asyncpg.Pool | None = None
    stack = None
    meter = None

    if settings.database_url:
        pool = await create_pool(settings.database_url)
        await run_migrations(pool)
        meter = PostgresUsageMeter(pool)
    google = build_google(settings, pool)
    drive = build_drive(settings, pool)
    apps = build_apps(settings, pool)
    own = build_own_apps(settings, pool)
    model_keys = build_model_keys(settings, pool, meter)
    web = build_web(settings)
    billing = build_billing(settings, pool, model_keys)
    browsers = build_browsers(settings, pool, billing)
    vault = build_vault(settings, pool, browsers)
    embedder = build_embedder(settings, meter)
    files = build_files(settings, pool, billing, embedder)
    build_images(settings, billing, meter, files)
    build_recordings(settings, billing, meter, files)
    build_videos(settings, billing, meter, files)
    reports = build_reports(settings, pool)

    if pool is not None:
        notes = NotesRepository(pool)
        pending = PendingActionsRepository(pool)
        reminders = RemindersRepository(pool)
        memory = PostgresMemoryStore(pool, embedder=embedder)
        tool_logger = ToolCallLogger(pool)
        conversations = ConversationsRepository(pool)
        user_settings = UserSettingsRepository(pool)
        stack = build_delivery_stack(
            pool, settings, user_settings, reminders, pending, meter, google, model_keys, files
        )
        jobs = stack.jobs
        tasks_store = TasksRepository(pool)
    else:
        notes = InMemoryNotesStore()
        pending = InMemoryPendingActionsStore()
        reminders = InMemoryRemindersStore()
        memory = InMemoryMemoryStore()
        tool_logger = NoOpToolCallLogger()
        conversations = None
        user_settings = InMemoryUserSettingsStore()
        jobs = InMemoryJobQueue()
        tasks_store = InMemoryTasksStore()

    saved_skills = skills_store(pool)
    findings = findings_store(pool)
    bots = build_bots(
        settings, pool, memory=memory, conversations=conversations, tasks=tasks_store, skills=saved_skills,
        findings=findings, files=files, reports=reports,
    )
    skills = Skills(saved_skills, bots=bots, billing=billing, user_settings=user_settings, google=google, web=web, apps=apps, files=files)
    app.state.bots = bots
    app.state.groups = Groups(conversations, bots) if conversations is not None else None
    app.state.files = files
    app.state.reports = reports
    reports.skills = skills
    if files is not None:
        files.skills = skills
    app.state.skills = skills
    app.state.findings = findings
    app.state.web = web
    app.state.user_settings = user_settings
    app.state.db_pool = pool
    app.state.settings = settings
    app.state.google = google
    app.state.drive = drive
    app.state.apps = apps
    app.state.own_apps = own
    app.state.model_keys = model_keys
    app.state.billing = billing
    app.state.browsers = browsers
    app.state.vault = vault
    app.state.memory = memory
    app.state.reminders = reminders
    app.state.jobs = jobs
    app.state.notifications = stack.notifications if stack is not None else None
    app.state.orchestrator = Orchestrator(
        settings,
        notes=notes,
        reminders=reminders,
        memory=memory,
        pending_actions=pending,
        tool_logger=tool_logger,
        conversations=conversations,
        user_settings=user_settings,
        jobs=jobs,
        usage_meter=meter,
        google=google,
        drive=drive,
        model_keys=model_keys,
        web=web,
        billing=billing,
        bots=bots,
        skills=skills,
        findings=findings,
        browsers=browsers,
        vault=vault,
        bot_chat=BotChat(
            bots, skills, user_settings=user_settings, google=google, browsers=browsers, web=web, billing=billing,
            apps=apps,
        ),
        apps=apps,
        files=files,
        reports=reports,
        own=own,
    )
    task_runner = build_task_runner(
        settings,
        app.state.orchestrator.llm,
        meter,
        tasks=tasks_store,
        pending_actions=pending,
        tool_logger=tool_logger,
        user_settings=user_settings,
        notes=notes,
        reminders=reminders,
        memory=memory,
        jobs=jobs,
        google=google,
        drive=drive,
        model_keys=model_keys,
        web=web,
        billing=billing,
        bots=bots,
        skills=skills,
        findings=findings,
        browsers=browsers,
        vault=vault,
        apps=apps,
        files=files,
        reports=reports,
        own=own,
    )
    # With a database the job worker runs tasks; without one they run in this process.
    dispatch = JobDispatcher(jobs) if pool is not None else InlineDispatcher(task_runner)
    app.state.tasks = TaskService(tasks_store, task_runner, pending, dispatch, billing, bots)
    skills.tasks = app.state.tasks
    app.state.suggestions = Suggestions(suggestions_store(pool), tasks=app.state.tasks, skills=skills)
    telegram_client = stack.telegram_client if stack is not None else None
    app.state.telegram = None
    app.state.notifier = stack.notifier if stack is not None else None
    if stack is not None:
        from jarvis_ai.channels.repository import ChannelsRepository

        app.state.telegram = TelegramService(
            channels=ChannelsRepository(pool),
            conversations=conversations,
            orchestrator=app.state.orchestrator,
            telegram=stack.adapters.get("telegram"),
            settings_store=user_settings,
            notes=notes,
            reminders=reminders,
            bot_username=settings.telegram_bot_username,
            feature_enabled=settings.feature_telegram,
            jobs=jobs,
            briefs=stack.briefs,
            memory=memory,
            files=files,
        )
    yield
    if telegram_client is not None:
        await telegram_client.aclose()
    if drive is not None:
        await drive.aclose()
    if google is not None:
        await google.aclose()
    if apps is not None:
        await apps.aclose()
    if own is not None:
        await own.aclose()
    if web is not None:
        await web.aclose()
    if browsers is not None:
        await browsers.aclose()
    if files is not None:
        await files.aclose()
    await billing.aclose()
    if pool is not None:
        await pool.close()


app = FastAPI(title="JARVIS AI", version="0.1.0", lifespan=lifespan)
app.include_router(channel_router)
app.include_router(memory_router)
app.include_router(usage_router)
app.include_router(reminders_router)
app.include_router(tasks_router)
app.include_router(google_router)
app.include_router(google_files_router)
app.include_router(apps_router)
app.include_router(own_apps_router)
app.include_router(model_keys_router)
app.include_router(billing_router)
app.include_router(bots_router)
app.include_router(groups_router)
app.include_router(builder_router)
app.include_router(skills_router)
app.include_router(findings_router)
app.include_router(suggestions_router)
app.include_router(browser_router)
app.include_router(vault_router)
app.include_router(files_router)
app.include_router(reports_router)


def get_orchestrator() -> Orchestrator:
    return app.state.orchestrator


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=32000)
    conversation_id: str | None = None
    # For a new chat. A chat that exists stays with its bot. Empty = the main bot.
    bot_id: str | None = Field(default=None, max_length=100)
    file_ids: list[str] = Field(default=[], max_length=MAX_ATTACHED)


class PendingActionResponse(BaseModel):
    action_id: str | None = None
    tool_call_id: str
    tool_name: str
    arguments: dict
    words: dict[str, str] | None = None  # how to ask, for tools of connected apps
    editable: list[str] = []  # the arguments whose text the user may rewrite
    reason: str = ""  # why this is asked although the bot may do it by itself


class ChatResponse(BaseModel):
    message: str
    conversation_id: str
    provider: str | None = None
    model: str | None = None
    source: str | None = None
    tools_used: list[str] | None = None
    pending_action: PendingActionResponse | None = None
    task_id: str | None = None
    bot_id: str | None = None  # the bot that was just made or changed, to link to
    files: list[dict] = []  # what it made: {id, name, mime, pages}
    reports: list[dict] = []  # the live reports it made or changed: {id, name, url}


class NotificationItem(BaseModel):
    id: str
    kind: str
    channel: str
    status: str
    ref_id: str | None = None
    error: str | None = None
    body: str | None = None
    created_at: str
    sent_at: str | None = None


class ActionStatusResponse(BaseModel):
    action_id: str
    status: str
    message: str | None = None
    tools_used: list[str] | None = None
    conversation_id: str | None = None
    task_id: str | None = None


def _iso(value) -> str | None:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


@app.get("/api/v1/notifications", response_model=list[NotificationItem])
async def list_notifications(
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
    limit: int = Query(default=50, ge=1, le=100),
) -> list[NotificationItem]:
    user_id = require_user_id(x_user_id)
    notifications = getattr(app.state, "notifications", None)
    if notifications is None or not user_id:
        return []
    rows = await notifications.list_for_user(user_id, limit)
    return [
        NotificationItem(
            id=row["id"],
            kind=row["kind"],
            channel=row["channel"],
            status=row["status"],
            ref_id=row.get("ref_id"),
            error=row.get("error"),
            body=row.get("body"),
            created_at=_iso(row.get("created_at")) or "",
            sent_at=_iso(row.get("sent_at")),
        )
        for row in rows
    ]


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}


@app.get("/ready")
async def ready() -> dict:
    from jarvis_ai.llm.factory import LLMProviderError, create_llm_provider

    llm_status = "ok"
    try:
        create_llm_provider(settings)
    except LLMProviderError as exc:
        llm_status = str(exc)

    db_status = "not_configured"
    pool = getattr(app.state, "db_pool", None)
    if pool is not None:
        try:
            async with pool.acquire() as conn:
                await conn.fetchval("SELECT 1")
            db_status = "ok"
        except Exception as exc:
            db_status = f"error: {exc}"

    degraded = llm_status != "ok" or (settings.database_url and db_status != "ok")
    return {
        "status": "degraded" if degraded else "ready",
        "llm_provider": settings.llm_provider,
        "llm_model": settings.llm_model,
        "llm": llm_status,
        "database": db_status,
    }


def require_user_id(x_user_id: str | None) -> str:
    pool = getattr(app.state, "db_pool", None)
    if pool is None:
        return x_user_id or ""
    if not x_user_id:
        raise HTTPException(status_code=401, detail="user_id required")
    return x_user_id


class ConversationSummary(BaseModel):
    id: str
    title: str | None = None
    created_at: str
    updated_at: str


class MessageItem(BaseModel):
    id: str
    role: str
    content: str
    metadata: dict
    created_at: str


@app.get("/api/v1/conversations", response_model=list[ConversationSummary])
async def list_conversations(
    request: Request,
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
    bot_id: str | None = Query(default=None, max_length=100),
) -> list[ConversationSummary]:
    user_id = require_user_id(x_user_id)
    orchestrator = get_orchestrator()
    items = await orchestrator.list_conversations_for_user(
        user_id, bot_id=await scope_for(request, user_id, bot_id)
    )
    return [ConversationSummary(**item) for item in items]


@app.get("/api/v1/conversations/{conversation_id}/messages", response_model=list[MessageItem])
async def list_conversation_messages(
    conversation_id: str,
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
) -> list[MessageItem]:
    user_id = require_user_id(x_user_id)
    orchestrator = get_orchestrator()
    rows = await orchestrator.list_messages_for_user(user_id, conversation_id)
    if rows is None:
        raise HTTPException(status_code=404, detail="conversation not found")
    items = [MessageItem(**row) for row in rows]
    for item in items:
        calls = (item.metadata or {}).get("tool_calls")
        if not calls or not (item is items[-1] or item.metadata.get("open")):  # only a question still open
            continue
        call = calls[0].get("function", {})
        name = call.get("name", "")
        try:
            arguments = json.loads(call.get("arguments") or "{}")
        except ValueError:
            arguments = {}
        extra = {"words": ask_words(name), "editable": editable(name, arguments)}
        item.metadata = {**item.metadata, **{k: v for k, v in extra.items() if v}}
    return items


@app.post("/api/v1/chat", response_model=ChatResponse)
async def chat(
    req: ChatRequest,
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
) -> ChatResponse:
    user_id = require_user_id(x_user_id) if getattr(app.state, "db_pool", None) else x_user_id
    orchestrator = get_orchestrator()
    result = await orchestrator.chat(
        req.message, req.conversation_id, user_id=user_id or None, bot_id=req.bot_id, file_ids=req.file_ids
    )
    status_code = result.pop("status_code", None)
    if status_code:
        raise HTTPException(status_code=status_code, detail=result.get("error", "error"))
    return ChatResponse(**result)


@app.post("/api/v1/chat/stream")
async def chat_stream(
    req: ChatRequest,
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
) -> StreamingResponse:
    user_id = require_user_id(x_user_id) if getattr(app.state, "db_pool", None) else x_user_id
    orchestrator = get_orchestrator()

    async def event_generator() -> AsyncIterator[str]:
        async for payload in orchestrator.stream_chat(
            req.message, req.conversation_id, user_id=user_id or None, bot_id=req.bot_id, file_ids=req.file_ids
        ):
            yield f"data: {payload}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")


class ApproveRequest(BaseModel):
    always: bool = False  # also stop asking about this kind of action, for this bot
    edits: dict[str, str] = Field(default={}, max_length=5)  # texts the user rewrote, by name; see actions/edit.py


@app.post("/api/v1/actions/{action_id}/approve", response_model=ChatResponse)
async def approve_action(
    action_id: str,
    body: ApproveRequest | None = None,
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
) -> ChatResponse:
    user_id = require_user_id(x_user_id) if getattr(app.state, "db_pool", None) else x_user_id
    always = body is not None and body.always
    edits = body.edits if body is not None else {}
    task_result = await _task_action("approve", action_id, user_id, always, edits)
    if task_result is not None:
        return ChatResponse(
            message=task_result["message"],
            conversation_id="",
            source="task",
            task_id=task_result["task_id"],
        )
    orchestrator = get_orchestrator()
    result = await orchestrator.approve_action(action_id, user_id or None, always=always, edits=edits)
    status_code = result.pop("status_code", None)
    if status_code:
        raise HTTPException(status_code=status_code, detail=result.get("error", "error"))
    return ChatResponse(
        message=result["message"],
        conversation_id=result["conversation_id"],
        provider=result.get("provider"),
        model=result.get("model"),
        source=result.get("source"),
        tools_used=result.get("tools_used"),
        pending_action=result.get("pending_action"),
        bot_id=result.get("bot_id"),
        files=result.get("files") or [],
        reports=result.get("reports") or [],
    )


@app.post("/api/v1/actions/{action_id}/reject", response_model=ActionStatusResponse)
async def reject_action(
    action_id: str,
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
) -> ActionStatusResponse:
    user_id = require_user_id(x_user_id) if getattr(app.state, "db_pool", None) else x_user_id
    task_result = await _task_action("reject", action_id, user_id)
    if task_result is not None:
        return ActionStatusResponse(**task_result)
    orchestrator = get_orchestrator()
    result = await orchestrator.reject_action(action_id, user_id or None)
    status_code = result.pop("status_code", None)
    if status_code:
        raise HTTPException(status_code=status_code, detail=result.get("error", "error"))
    return ActionStatusResponse(
        action_id=result["action_id"],
        status=result["status"],
        message=result.get("message"),
    )


async def _task_action(
    kind: str, action_id: str, user_id: str | None, always: bool = False, edits: dict[str, str] | None = None
) -> dict | None:
    """Approvals that belong to a background task go to the task service."""
    service: TaskService | None = getattr(app.state, "tasks", None)
    if service is None or not user_id:
        return None
    try:
        if kind == "approve":
            return await service.approve_action(action_id, user_id, always=always, edits=edits)
        return await service.reject_action(action_id, user_id)
    except EditError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except TaskConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
