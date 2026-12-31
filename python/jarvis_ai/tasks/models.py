"""Task and step records shared by the stores, runner and API."""

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

TaskStatus = Literal["queued", "running", "waiting", "watching", "done", "failed", "cancelled"]
StepStatus = Literal["pending", "running", "waiting", "done", "failed", "skipped"]
ModelTier = Literal["big", "small", "none"]

ACTIVE_STATUSES: tuple[str, ...] = ("queued", "running", "waiting", "watching")  # waiting: for the user; watching: for an email
FINAL_STATUSES: tuple[str, ...] = ("done", "failed", "cancelled")


FOR_A_BOT = (
    "(Another of the user's bots gave you this part of its work, and it writes the final answer. It sees only your answer: put in every fact it needs, "
    "each with its link, and say what you couldn't find or do.)"
)


@dataclass(frozen=True)
class StepSpec:
    """A step as the planner wrote it, before it is stored."""

    name: str
    model_tier: ModelTier = "small"
    tool: str | None = None
    arguments: dict[str, Any] | None = None


@dataclass
class TaskStep:
    id: str
    task_id: str
    idx: int
    name: str
    model_tier: str
    tool: str | None = None
    arguments: dict[str, Any] | None = None
    status: str = "pending"
    output: str | None = None
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: Decimal | None = None
    action_id: str | None = None
    ask: dict[str, Any] | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None

    @property
    def tokens(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass
class Task:
    id: str
    user_id: str
    title: str
    request: str
    status: str
    created_at: datetime
    updated_at: datetime
    bot_id: str | None = None
    source: str = "user"  # user | skill | routine | trigger | try (a routine that is switched off) | bot (another bot gave it)
    skill_id: str | None = None
    input: str | None = None  # what started it, such as an email. Other people's words, already marked as such
    result: str | None = None
    error: str | None = None
    sources: list[str] = field(default_factory=list)
    started_at: datetime | None = None
    finished_at: datetime | None = None
    goal: dict[str, Any] | None = None  # open-ended tasks only; see tasks/goal.py
    check_at: datetime | None = None  # when to look for the email again
    notes: list[dict[str, str]] = field(default_factory=list)  # what the user added while it was going: {"text", "at"}
    notes_read: int = 0  # how many of those the task has taken in
    parent_id: str | None = None  # the task that gave this one its work, see tasks/handover.py
    said: str | None = None  # then request is another bot's words, and this is what the user asked that bot
    limit_inr: Decimal | None = None  # its share of the first task's spending limit
    pinned: bool = False  # on the Files screen
    steps: list[TaskStep] = field(default_factory=list)

    @property
    def words(self) -> str:
        """The request, and what the user added since. It says what the task is about. What the user allowed is in own_words."""
        return "\n".join([self.request, *(n["text"] for n in self.notes)])

    @property
    def own_words(self) -> str:
        """Only what the user wrote. Another bot's words can come from a web page, so rules about what the user wants must read only this."""
        return "\n".join([self._user_said, *(n["text"] for n in self.notes)])

    @property
    def _user_said(self) -> str:
        return self.request if self.parent_id is None else self.said or ""

    @property
    def asked(self) -> str:
        """The same as words for the model, which has to know that the later words count more."""
        return self._with_notes(self.request)

    @property
    def user_asked(self) -> str:
        """The same as own_words for the model."""
        return self._with_notes(self._user_said)

    def _with_notes(self, request: str) -> str:
        if not self.notes:
            return request
        added = "\n".join(f"- {n['text']}" for n in self.notes)
        return f"{request}\n\nThe user added this later. Where it differs from the above, it counts instead, and the last line counts most:\n{added}"

    @property
    def given(self) -> str:
        """What the user asked and what started it, for the model."""
        if self.parent_id is not None:
            return f"{self.asked}\n\n{FOR_A_BOT}"
        return f"{self.asked}\n\nWhat started this task:\n{self.input}" if self.input else self.asked

    @property
    def has_news(self) -> bool:
        """The user added something that the task hasn't taken in yet."""
        return len(self.notes) > self.notes_read

    @property
    def tokens(self) -> int:
        return sum(step.tokens for step in self.steps)

    @property
    def cost_usd(self) -> Decimal | None:
        known = [step.cost_usd for step in self.steps if step.cost_usd is not None]
        return sum(known, Decimal(0)) if known else None

    def waiting_step(self) -> TaskStep | None:
        return next((s for s in self.steps if s.status == "waiting"), None)
