"""Per-request context passed into tool handlers."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Protocol


class NotesStore(Protocol):
    async def create(self, user_id: str, content: str) -> str: ...

    async def get_for_user(self, user_id: str, note_id: str) -> Any | None: ...

    async def list_recent(self, user_id: str, limit: int = 10) -> list[Any]: ...


class RemindersStore(Protocol):
    async def create(
        self,
        user_id: str,
        message: str,
        due_at: Any,
        *,
        timezone: str = "UTC",
        rrule: str | None = None,
        source: str = "chat",
        lead_minutes: int | None = None,
        status: str = "scheduled",
    ) -> str: ...

    async def list_for_user(self, user_id: str, include_done: bool = False) -> list[Any]: ...

    async def list_due(self, user_id: str, now: Any | None = None) -> list[Any]: ...

    async def get_for_user(self, user_id: str, reminder_id: str) -> Any | None: ...

    async def apply_delivery(self, reminder_id: str, *, status: str, due_at: Any = None, last_fired_at: Any = None, done: bool | None = None) -> bool: ...


class JobQueue(Protocol):
    async def enqueue(
        self,
        *,
        kind: str,
        user_id: str,
        run_at: Any,
        payload: dict[str, Any] | None = None,
        dedupe_key: str | None = None,
        max_attempts: int = 5,
    ) -> Any: ...

    async def cancel_by_dedupe(self, dedupe_key: str) -> None: ...


class MemoryStore(Protocol):
    async def add_fact(self, user_id: str, content: str, source: str = "chat") -> str: ...

    async def search(self, user_id: str, query: str, limit: int = 5) -> list[Any]: ...


class PendingActionsStore(Protocol):
    async def create(
        self,
        user_id: str,
        tool_call_id: str,
        tool_name: str,
        arguments: dict[str, Any],
        messages: list[dict[str, Any]],
        conversation_id: str | None = None,
        reason: str = "",
    ) -> str: ...

    async def get_for_user(self, action_id: str, user_id: str) -> Any | None: ...

    async def set_status(
        self, action_id: str, user_id: str, status: str, *, only_if: str | None = "pending"
    ) -> bool: ...


class ToolCallLogStore(Protocol):
    async def log(
        self,
        user_id: str | None,
        tool_name: str,
        arguments: dict[str, Any],
        result: str,
    ) -> None: ...


@dataclass
class ToolContext:
    """Identity and services available during tool execution."""

    user_id: str | None = None
    timezone: str = "UTC"
    notes: NotesStore | None = None
    reminders: RemindersStore | None = None
    memory: MemoryStore | None = None
    jobs: JobQueue | None = None
    google: Any | None = None  # GoogleService, when set up
    web: Any | None = None  # WebService, when set up
    apps: Any | None = None  # AppsService, when set up
    apps_prompt: str = ""  # what the model must know about the user's connected apps
    drive: Any = None  # google/drive.py: the Google files the user picked
    drive_prompt: str = ""
    approved: bool = False  # the user said yes to exactly the call that is running
    apps_to_open: dict[str, Any] = field(default_factory=dict)  # the main chat's connected apps, a Brief by id: their tools wait for open_app
    files: Any | None = None  # Files, when set up
    conversation_id: str | None = None  # the chat this is in
    group: str = ""  # the name of the bot that acts, when that chat is a group
    made: list[dict[str, Any]] = field(default_factory=list)  # filled by the file tools: what to show beside the answer
    reports: Any | None = None  # Reports, when set up
    wrote: list[dict[str, Any]] = field(default_factory=list)  # filled by the report tools: {id, name, url}
    skill_id: str | None = None  # the skill or routine this task runs
    billing: Any | None = None  # Billing, for daily limits
    skills: Any | None = None  # Skills service
    findings: Any | None = None  # what its bots found in earlier tasks
    bot_scope: str | None = None  # whose skills; None = the main bot
    rules: dict[str, str] = field(default_factory=dict)  # what this bot may do without asking
    job: str = ""  # the bot's job, in the user's words
    hidden: frozenset[str] = frozenset()  # tools the user's plan doesn't have
    bot_chat: Any | None = None  # BotChat, to make and change bots; chats only
    llm: Callable[[], Awaitable[Any]] | None = None  # the user's model, for tools that need one
    said: str = ""  # the user's own message in this turn, since a model may leave part of it out
    bot_id: str | None = None  # set by create_bot and change_bot: the bot to link to
    browser: Any | None = None  # Browsers, when set up; background tasks only
    vault: Any | None = None  # Vault, when set up: saved logins and API keys
    vault_prompt: str = ""  # which of them this bot may use
    own: Any | None = None  # OwnApps, when set up: apps the user added
    follow_links: bool = False  # read_page also lists the page's links, and they may be opened
    task_id: str | None = None
    task_text: str = ""
    task_asked: str = ""  # the same for a model, which has to know that what the user added later counts more
    started_by: str = ""  # what started the task, such as an email. Other people's words, already marked as such
    wait: dict[str, Any] | None = None  # set by wait_for_reply: the task sleeps after this step
    team: list[Any] = field(default_factory=list)  # the bots that can take some of this task's work
    team_prompt: str = ""  # who they are
    handover: dict[str, Any] | None = None  # set by give_to_bot: the task sleeps until that bot has finished
    broke: Callable[[], bool] | None = None  # whether the money this task may spend is nearly gone
    ran_out: bool = False  # the model had to answer with what it had, because of that
    check: Callable[[], Awaitable[None]] | None = None  # raises when the task should stop now
