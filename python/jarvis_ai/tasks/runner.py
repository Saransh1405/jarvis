"""Run a task: plan once with the big model, then each step with the small model or a tool.

All state lives in the task store, so a run can stop at any step (approval, crash, cancel)
and a later run picks up at the first step that is not finished.
"""

import logging
import re
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from decimal import Decimal
from functools import partial
from typing import Any

from openai import RateLimitError

from jarvis_ai.actions.models import PendingActionRecord
from jarvis_ai.apps.catalog import app_tool, title as app_title
from jarvis_ai.bots import MAIN, Bot, BotUnavailable, bot_prompt
from jarvis_ai.browser import BROWSER_PROMPT
from jarvis_ai.google import google_prompt
from jarvis_ai.llm.agent_types import ToolCall
from jarvis_ai.llm.base import DEFAULT_SYSTEM_PROMPT, LLMProvider
from jarvis_ai.llm.errors import explain_model_error
from jarvis_ai.llm.files import files_open
from jarvis_ai.llm.patience import is_busy, patiently
from jarvis_ai.llm.usage import UsageTally, spent_here, usage_scope, usage_tally
from jarvis_ai.memory.recall import memory_block
from jarvis_ai.model_keys import llm_for
from jarvis_ai.orchestrator.agent_loop import (
    DEFAULT_MAX_TURNS,
    resume_agent_after_approval,
    resume_agent_with_answer,
    run_agent_with_messages,
)
from jarvis_ai.orchestrator.second_look import needs_look, second_look
from jarvis_ai.tools.own_tools import OWN_TOOLS
from jarvis_ai.policy.decisions import PolicyDecision
from jarvis_ai.policy.engine import PolicyEngine
from jarvis_ai.policy.rules import never
from jarvis_ai.tasks.goal import STOPPED, GoalRun, links, named_in, new_goal
from jarvis_ai.tasks.handover import (
    LEAST_INR,
    MAX_HANDOVERS,
    TEAM_LABEL,
    handover_ask,
    is_handover,
    limit_of,
    report_back,
    share_of,
    team_prompt,
)
from jarvis_ai.tasks.models import ACTIVE_STATUSES, FINAL_STATUSES, StepSpec, Task, TaskStep
from jarvis_ai.tasks.money import home
from jarvis_ai.tasks.planner import (
    PLAN_SYSTEM,
    Plan,
    RESEARCH_AGAIN,
    WHOLE,
    asked_for,
    only_new,
    deterministic_plan,
    drifted,
    fallback_plan,
    is_news,
    is_research,
    looks_further,
    parse_plan,
    plan_prompt,
    short_title,
    with_answer,
)
from jarvis_ai.tasks.watch import FIRST_CHECK, REPLY_ASK, WAIT_TOOL, wait_ask
from jarvis_ai.tools.base import NotPossible
from jarvis_ai.tools.context import ToolContext
from jarvis_ai.tools.file_tools import files_prompt
from jarvis_ai.tools.read_files import read_skill_files
from jarvis_ai.tools.report_tools import REPORTS_PROMPT
from jarvis_ai.tools.skill_tools import FILES_COME
from jarvis_ai.user_settings.tz import resolve_zone
from jarvis_ai.web.dates import period_start
from jarvis_ai.tools.registry import ToolRegistry
from jarvis_ai.tools.outside import inside, ours, outside_text
from jarvis_ai.tools.team_tools import GIVE_TOOL
from jarvis_ai.user_settings.formatting import coming_days, now_local_iso
from jarvis_ai.web import WEB_PROMPT

logger = logging.getLogger(__name__)

PRIOR_OUTPUT_LIMIT = 2000
CHANGED_OUTPUT_LIMIT = 12_000  # a result that has to be written again with a change must be there in full
CHANGE_STEP = "Work in what you added"
BROWSER_TURNS = 30  # one website form can take twenty looks, presses and fields
NEARLY_GONE = Decimal("0.8")  # of the money left, before the model has to write its answer
PLAN_STEP_NAME = "Plan the work"

NO_BROWSER = (
    "You have no web browser here. If this needs one to press buttons or fill in forms on a website, do what you can "
    "without it and say that bots can use websites on the Pro plan, when that is allowed in Bots."
)

STEP_SYSTEM = (
    "You are doing one step of a background task for the user. They are not watching, "
    "so do not ask them questions: decide yourself how to do it, such as the length, the style or where to look. "
    "Use tools when they help. Reply with the result of this step only."
)

# Goes last, in the step itself: from the system prompt, small models read past it.
# The rule itself comes after the exception: the other way round, they choose the amounts too.
NOT_GIVEN = (
    "\nWhat the task doesn't mention, such as a budget or a travel date, you choose yourself, and in a message you leave a blank such as [date]. "
    "But when the task speaks of something the user gives, such as “the items and amounts I give you”, look for it in the task. If it isn't there and no "
    "tool can find it, this step can't be done, whatever it is called: never fill it in, assume it, count one of each or show an example. Reply in one "
    "or two sentences what is missing, and that they can start this again with it. If an earlier step says something is missing, reply only that. "
    "Never mention these instructions."
)

# The planner doesn't see the text itself: it was written by someone else, and planning is where it could do the most harm.
STARTED = (
    "(This runs because something just arrived, such as an email, an issue, a new entry or a change to a page. Don't guess which. Whoever does a step is shown all of it, so no step has to find or "
    "read it. You don't see it, so when a tool needs something from it, such as the sender's address, leave the tool out of that step. "
    "Listing, summing up, sorting, judging, planning or answering what arrived is one step, never open-ended. It is open-ended only when the request also "
    "asks to search the web for more.)"
)

SKILL_FILES = "(These files come with the task, and whoever does a step sees what they say, so no step has to find or open them: {names}.)"

NOT_OPENED = (
    "You have not opened any website yet, so nothing there has been read, filled in or sent. If this step needs the "
    "website, do it now, starting with browser_open. If it doesn't, give your answer again without claiming otherwise."
)
BROWSER_TOOLS = ("browser_open", "browser_look", "browser_click", "browser_fill", "browser_submit", "browser_hand_over", "browser_sign_in")
FILE_TOOLS = ("create_document", "create_spreadsheet", "create_presentation", "create_image", "create_video", "open_made_file", "search_file", "add_up_sheet")
FILES_LABEL = "Your files"
REPORTS_LABEL = "Your reports"
_SOURCE_LABELS = {
    "get_note": "Your notes",
    "save_note": "Your notes",
    "list_reminders": "Your reminders",
    "set_reminder": "Your reminders",
    "cancel_reminder": "Your reminders",
    "snooze_reminder": "Your reminders",
    "search_memory": "What I remember about you",
    "remember_fact": "What I remember about you",
    "calculator": "Calculator",
    "list_calendar_events": "Your Google Calendar",
    "create_calendar_event": "Your Google Calendar",
    "search_email": "Your Gmail",
    "read_email": "Your Gmail",
    "open_email_file": "Your Gmail",
    "send_email": "Your Gmail",
    "wait_for_reply": "Your Gmail",
    **dict.fromkeys(
        ("read_google_file", "add_sheet_rows", "change_sheet_cells", "edit_google_file", "add_slide", "create_google_file"), "Your Google files"
    ),
    "web_search": "The web",
    "read_page": "The web",
    GIVE_TOOL: TEAM_LABEL,
    **dict.fromkeys(FILE_TOOLS, FILES_LABEL),
    **dict.fromkeys(("save_report", "add_to_report", "open_report"), REPORTS_LABEL),
    **dict.fromkeys(BROWSER_TOOLS, "Its browser"),
    **dict.fromkeys(("api_get", "api_send"), "Services you gave an API key for"),
    **dict.fromkeys(("own_app_tools", "own_look", "own_change"), "Apps you added"),
}
_CUT_OFF = "Error: this was interrupted, so it may or may not have happened. Check before doing it again."
_INTERRUPTED = (
    "I was interrupted after you said yes, so I can’t tell whether it went through. "
    "Check the website before you try again."
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def tool_error(output: str) -> str | None:
    """Tools report a problem as text starting with "Error:". The user reads what follows it."""
    if not output.startswith("Error:"):
        return None
    problem = output.removeprefix("Error:").strip()
    return problem[:1].upper() + problem[1:] or "That didn’t work."


def source_label(tool_name: str) -> str:
    if (found := app_tool(tool_name)) is not None:
        return f"Your {found[0].name}"
    return _SOURCE_LABELS.get(tool_name, tool_name.replace("_", " ").capitalize())


@dataclass
class StepOutcome:
    status: str  # done | waiting (for the user) | watching (for an email or another bot) | failed
    output: str | None = None
    ask: dict[str, Any] | None = None
    tools_used: list[str] = field(default_factory=list)


class TaskActions:
    """Pending-actions store that tags every approval it creates with one task."""

    def __init__(self, inner, task_id: str) -> None:
        self._inner = inner
        self._task_id = task_id

    async def create(self, user_id, tool_call_id, tool_name, arguments, messages, conversation_id=None, reason=""):
        return await self._inner.create(
            user_id=user_id,
            tool_call_id=tool_call_id,
            tool_name=tool_name,
            arguments=arguments,
            messages=messages,
            conversation_id=conversation_id,
            task_id=self._task_id,
            reason=reason,
        )

    async def get_for_user(self, action_id, user_id):
        return await self._inner.get_for_user(action_id, user_id)

    async def set_status(self, action_id, user_id, status, *, only_if="pending"):
        return await self._inner.set_status(action_id, user_id, status, only_if=only_if)


_NOTE = re.compile(r"\b(?:notes?|save|remember|jot)\b", re.IGNORECASE)


def _not_asked(task: Task) -> set[str]:
    """Tools a run of a skill has no use for. Small models take "every day" for a new skill and "write down" for a note."""
    if task.skill_id is None:
        return set()
    if _NOTE.search(task.words):
        return {"save_skill"}
    # With something that started it, they look for it in the notes instead of reading it.
    return {"save_skill", "save_note", *(["get_note"] if task.input else [])}


def _whole(work: list[TaskStep]) -> bool:
    """The task wasn't split into steps."""
    return len(work) == 1 and work[0].name == WHOLE


class TaskRunner:
    def __init__(
        self,
        store,
        *,
        planner_llm: LLMProvider,
        step_llm: LLMProvider | None = None,
        registry: ToolRegistry,
        pending_actions,
        policy: PolicyEngine | None = None,
        tool_logger=None,
        user_settings=None,
        notes=None,
        reminders=None,
        memory=None,
        jobs=None,
        google=None,
        drive=None,
        apps=None,
        model_keys=None,
        web=None,
        billing=None,
        bots=None,
        skills=None,
        findings=None,
        browsers=None,
        files=None,
        reports=None,
        vault=None,
        own=None,
        max_turns: int = DEFAULT_MAX_TURNS,
        usd_inr: float = 88,
    ) -> None:
        self._store = store
        self._planner = planner_llm
        self._step_llm = step_llm or planner_llm
        self._registry = registry
        self._pending = pending_actions
        self._policy = policy or PolicyEngine()
        self._tool_logger = tool_logger
        self._user_settings = user_settings
        self._notes = notes
        self._reminders = reminders
        self._memory = memory
        self._jobs = jobs
        self._google = google
        self._drive = drive
        self._apps = apps
        self._model_keys = model_keys
        self._web = web
        self._billing = billing
        self._bots = bots
        self._skills = skills
        self._findings = findings
        self._browsers = browsers
        self._files = files
        self._reports = reports
        self._vault = vault
        self._own = own
        self._max_turns = max_turns
        self._rate = Decimal(str(usd_inr))
        self._goals = GoalRun(self, self._rate)
        self.dispatch = None  # starts a task; set by TaskService

    # ---------- public ----------

    async def run(self, user_id: str, task_id: str) -> None:
        """Run from the first unfinished step until the task waits, fails or is done."""
        try:
            settled = await self._run(user_id, task_id)
        except Exception as exc:
            logger.exception("task %s crashed", task_id)
            settled = await self._store.transition(
                task_id,
                ("queued", "running"),
                "failed",
                error=f"Something went wrong: {exc}"[:500],
                finished_at=_now(),
            )
        await self.tidy_browser(user_id, task_id)
        if not settled:
            return
        task = await self._store.get(user_id, task_id)
        if task is None:
            return
        await report_back(self._store, self.dispatch, task)
        if self._skills is not None and (told := await self._for_routine(task)) is not None:
            try:
                await self._skills.settled(told)
            except Exception:
                logger.exception("could not report on routine task %s", task_id)

    async def _for_routine(self, task: Task) -> Task | None:
        """The task, when a routine's user should hear about it. A helper of a routine only matters when it needs the user."""
        if task.parent_id is None:
            return task if task.source in ("routine", "trigger") else None
        first = await self._store.get(task.user_id, task.parent_id) if task.status == "waiting" else None
        return replace(task, skill_id=first.skill_id) if first is not None and first.source in ("routine", "trigger") else None

    async def tidy_browser(self, user_id: str, task_id: str) -> None:
        """Close the task's browser when the task is over; keep it a while when it waits for the user."""
        if self._browsers is None:
            return
        task = await self._store.get(user_id, task_id)
        if task is not None and task.status == "waiting":
            await self._browsers.park(task_id)
        elif task is None or task.status in (*FINAL_STATUSES, "watching"):
            await self._browsers.close(task_id, force=task is None or task.status == "cancelled")

    def is_interactive(self, tool_name: str) -> bool:
        tool = self._registry.get(tool_name)
        return tool is not None and tool.interactive

    async def resume_after_approval(self, record: PendingActionRecord, note: str = "") -> StepOutcome:
        """Run the approved call for the waiting step. The caller re-queues the task if done. note = for the model, such as what the user rewrote."""
        task, step = await self._waiting_step(record)
        bot = await self._bots.resolve(task.user_id, task.bot_id) if self._bots is not None else MAIN
        outcome = await self._run_approved(task, step, record, bot, note)
        if outcome.status == "failed":
            await self._store.transition(
                task.id, ("waiting",), "failed", error=outcome.output, finished_at=_now()
            )
        elif outcome.status == "watching":
            await self.fall_asleep(task, ("waiting",))
        return outcome

    async def _carry_on(self, task: Task, step: TaskStep, bot: Bot) -> StepOutcome | None:
        """The step had an approval handed to this run by TaskService. None when it has not."""
        if not step.action_id or self._pending is None:
            return None
        record = await self._pending.get_for_user(step.action_id, task.user_id)
        if record is None or not self.is_interactive(record.tool_name):
            return None
        # Marked before it runs: if this process dies, nobody presses the button a second time.
        if not await self._pending.set_status(record.id, task.user_id, "executed", only_if="executing"):
            outcome = StepOutcome("failed", _INTERRUPTED)
            await self._save_step(task, step, outcome, UsageTally())
            return outcome
        return await self._run_approved(task, step, record, bot)

    async def _run_approved(self, task: Task, step: TaskStep, record: PendingActionRecord, bot: Bot, note: str = "") -> StepOutcome:
        ctx = await self._tool_context(task, bot)
        with usage_scope("task_step", user_id=task.user_id, task_id=task.id, conversation_id=None, bot_id=bot.scope), usage_tally() as tally:
            try:
                if record.tool_name == REPLY_ASK:  # the user has seen the answer they waited for
                    seen = record.arguments
                    outcome = StepOutcome("done", f"{seen['from']} replied: {seen['subject']}\n\n{seen['message']}")
                elif step.tool:
                    ctx.approved = True
                    try:
                        output = await self._registry.run(record.tool_name, record.arguments, ctx)
                    finally:
                        ctx.approved = False
                    await self._log_tool(ctx, record.tool_name, record.arguments, output)
                    problem = tool_error(output)
                    if problem and task.goal is None:
                        outcome = StepOutcome("failed", problem, tools_used=[record.tool_name])
                    else:  # an open-ended task reads the problem and finds another way
                        outcome = StepOutcome("done", output if task.goal is None else output + note, tools_used=[record.tool_name])
                else:
                    llm, messages = await llm_for(self._model_keys, task.user_id, self._step_llm), list(record.messages)
                    with await self._open_files(task, messages, llm):
                        result = await resume_agent_after_approval(
                            llm,
                            self._registry,
                            messages,
                            ToolCall(id=record.tool_call_id, name=record.tool_name, arguments=record.arguments),
                            ctx,
                            max_turns=self._turns(ctx),
                            policy=self._policy,
                            pending_store=TaskActions(self._pending, task.id),
                            tool_logger=self._tool_logger,
                            note=note,
                        )
                    outcome = self._agent_outcome(result)
            except Exception as exc:
                logger.exception("task %s step %s failed after approval", task.id, step.idx)
                outcome = StepOutcome("failed", await self._why(task.user_id, exc))
        outcome = self._asleep(task, outcome, ctx)
        await self._save_step(task, step, outcome, tally)
        return outcome

    def _asleep(self, task: Task, outcome: StepOutcome, ctx: ToolContext) -> StepOutcome:
        """The step asked to wait for an email or gave work to another bot, on its own or through the model."""
        if outcome.status == "done" and ctx.handover is not None:
            return StepOutcome("watching", ask=handover_ask(task, ctx.handover), tools_used=outcome.tools_used)
        if outcome.status != "done" or ctx.wait is None:
            return outcome
        return StepOutcome("watching", ask=wait_ask(task, ctx.wait), tools_used=outcome.tools_used)

    async def reject(self, record: PendingActionRecord) -> None:
        task, step = await self._waiting_step(record)
        await self._store.update_step(
            step.id, status="skipped", output="You said no.", finished_at=_now()
        )
        await self._store.transition(
            task.id,
            ("waiting",),
            "cancelled",
            result=(
                f"Stopped. You said no, so I didn’t press “{record.arguments.get('button')}”."
                if record.tool_name == "browser_submit"
                else "Stopped at the part you had to do on the website."
                if record.tool_name == "browser_hand_over"
                else f"Stopped. You said no to “{app_title(record.tool_name) or record.tool_name.replace('_', ' ')}”."
            ),
            finished_at=_now(),
        )
        await self.tidy_browser(record.user_id, task.id)

    # ---------- the loop ----------

    async def _run(self, user_id: str, task_id: str) -> bool:
        """True when this call finished the task, stopped it, or left it waiting for the user."""
        task = await self._store.get(user_id, task_id)
        if task is None or task.status not in ("queued", "running"):
            return False
        if task.status == "queued":
            started = task.started_at or _now()
            if not await self._store.transition(task_id, ("queued",), "running", started_at=started):
                return False
        if not task.steps:
            first = None if task.notes else deterministic_plan(task.request, self._registry)
            await self._store.add_steps(
                task_id,
                first.steps if first else [StepSpec(name=PLAN_STEP_NAME, model_tier="big")],
            )

        if self._web is not None:
            self._web.allow(user_id, task.own_words, ours(task.input or ""))
        while True:
            task = await self._store.get(user_id, task_id)
            if task is None or task.status != "running":
                return False  # cancelled, or another run moved it on
            paused = task.waiting_step()
            if paused is not None:  # an earlier run died between pausing the step and pausing the task
                if (paused.ask or {}).get("tool_name") == WAIT_TOOL or is_handover(paused):
                    return await self.fall_asleep(task)
                return await self._store.transition(task_id, ("running",), "waiting")
            if task.has_news:
                await self._take_in(task)
                continue
            step = next((s for s in task.steps if s.status in ("pending", "running")), None)
            if step is None and (task.goal is None or task.goal["result"]):
                if await self._finish(task):
                    return True
                continue  # stopped by the user, or they added something just now
            try:  # checked before every step, so a pause or the spending limit stops a long task
                bot = await self._bots.ready(user_id, task.bot_id) if self._bots is not None else MAIN
            except (BotUnavailable, LookupError) as exc:
                return await self._store.transition(
                    task_id, ("running",), "failed", error=str(exc), finished_at=_now()
                )
            if step is None:
                try:
                    settled = await self._goals.turn(task, bot)
                except Exception as exc:
                    logger.exception("task %s stopped while choosing what to do", task_id)
                    why = await self._why(user_id, exc)
                    return await self._store.transition(task_id, ("running",), "failed", error=why, finished_at=_now())
                if settled is not None:
                    return settled
                continue
            if task.goal is None and self._spent_up(task, step, bot):
                return await self._stop_short(task)
            outcome = await self._carry_on(task, step, bot) if step.status == "running" else None
            if outcome is None and task.goal is not None and step.model_tier != "big":
                await self._store.update_step(step.id, status="skipped", output=_CUT_OFF, finished_at=_now())
                continue
            if outcome is None:
                outcome = await self._execute(task, step, await self._tool_context(task, bot), bot)
            if outcome.status == "waiting":
                return await self._store.transition(task_id, ("running",), "waiting")
            if outcome.status == "watching":
                return await self.fall_asleep(task)
            if outcome.status == "failed":
                return await self._store.transition(
                    task_id, ("running",), "failed", error=outcome.output, finished_at=_now()
                )

    async def _execute(self, task: Task, step: TaskStep, ctx: ToolContext, bot: Bot) -> StepOutcome:
        await self._store.update_step(step.id, status="running", started_at=_now())
        step_type = "task_plan" if step.model_tier == "big" else "task_step"
        with usage_scope(step_type, user_id=task.user_id, task_id=task.id, conversation_id=None, bot_id=bot.scope), usage_tally() as tally:
            try:
                if step.model_tier == "big":
                    outcome = await self._plan(task, ctx, bot)
                elif step.tool:
                    outcome = await self._tool_step(task, step, ctx)
                    if outcome is None:  # the planned call didn't work, so let the model find a way
                        outcome = await self._model_step(task, step, ctx, bot)
                else:
                    outcome = await self._model_step(task, step, ctx, bot)
            except Exception as exc:
                logger.exception("task %s step %s failed", task.id, step.idx)
                outcome = StepOutcome("failed", await self._why(task.user_id, exc))
        outcome = self._asleep(task, outcome, ctx)
        await self._save_step(task, step, outcome, tally)
        return outcome

    # ---------- work given to another bot ----------

    def _left(self, task: Task, bot: Bot) -> Decimal | None:
        """Rupees a request that several bots work on may still cost, this task's share of it. None = only one bot works on it."""
        if task.limit_inr is None and TEAM_LABEL not in task.sources:
            return None
        return limit_of(task, bot) - (task.cost_usd or Decimal(0)) * self._rate

    def _spent_up(self, task: Task, step: TaskStep, bot: Bot) -> bool:
        left = self._left(task, bot)
        # What another bot answered is paid for, so it is still written up.
        return left is not None and left <= 0 and "answer" not in (step.ask or {})

    async def _stop_short(self, task: Task) -> bool:
        """The money is gone, so what is done so far is the result."""
        for step in task.steps:
            if step.status in ("pending", "running"):
                await self._store.update_step(step.id, status="skipped", finished_at=_now())
        outputs = [s.output for s in task.steps if s.status == "done" and s.output and s.model_tier != "big"]
        text = (inside(outputs[-1]) or outputs[-1]) if outputs else ""
        return await self._store.transition(
            task.id, ("running",), "done", result=f"{text}\n\n{STOPPED['budget']}".strip(), finished_at=_now()
        )

    async def _team(self, task: Task, bot: Bot) -> list[Bot]:
        """The bots that can take some of this task's work. A helper can't pass work on, so bots can't go round in circles."""
        if self._bots is None or task.parent_id is not None or self._registry.get(GIVE_TOOL) is None or GIVE_TOOL in never(bot.rules):
            return []
        left = limit_of(task, bot) - (task.cost_usd or Decimal(0)) * self._rate
        if share_of(left) < LEAST_INR:
            return []
        if TEAM_LABEL in task.sources and len(await self._store.children(task.user_id, [task.id])) >= MAX_HANDOVERS:
            return []
        return await self._bots.helpers(task.user_id, bot)

    async def fall_asleep(self, task: Task, before: tuple[str, ...] = ("running",)) -> bool:
        """Until an email comes, or the bot that got some of the work has finished. That bot's task starts here."""
        now = await self._store.get(task.user_id, task.id)
        step = now.waiting_step() if now is not None else None
        child = None
        if now is not None and step is not None and is_handover(step):
            ask = step.ask
            child = await self._store.get(task.user_id, ask["child_id"])
            if child is None:
                bot = await self._bots.resolve(task.user_id, task.bot_id)
                left = limit_of(now, bot) - (now.cost_usd or Decimal(0)) * self._rate
                work = ask["arguments"]["work"]
                child = await self._store.create(
                    task.user_id, short_title(work), work, bot_id=ask["bot_id"], source="bot",
                    id=ask["child_id"], parent_id=task.id, said=now.own_words, limit_inr=max(share_of(left), LEAST_INR),
                )
        if not await self._store.transition(task.id, before, "watching", check_at=_now() + FIRST_CHECK):
            if child is not None:  # the user stopped the first task just now
                await self._store.transition(child.id, ACTIVE_STATUSES, "cancelled", result="Stopped. You cancelled it.", finished_at=_now())
            return False
        if child is not None and child.status == "queued" and child.started_at is None:  # a run that starts again finds it going already
            await self.dispatch(child)
        return True

    async def _take_in(self, task: Task) -> None:
        """The user added something. What was planned before must not simply go ahead."""
        for step in task.steps:
            if step.status == "pending" and step.tool:  # its arguments were filled in without it
                await self._store.update_step(step.id, model_tier="small", tool=None, arguments=None)
        if task.goal is not None:
            task.goal["done_when"] += [f"What the user added is done: {n['text']}" for n in task.notes[task.notes_read:]]
            task.goal["result"] = task.goal["stopped"] = None
            await self._store.update(task.id, goal=task.goal)
        elif not any(s.status in ("pending", "running") for s in task.steps):
            await self._store.add_steps(task.id, [StepSpec(name=CHANGE_STEP, model_tier="small")])
        await self._store.update(task.id, notes_read=len(task.notes))

    async def _finish(self, task: Task) -> bool:
        outputs = [s.output for s in task.steps if s.status == "done" and s.output and s.model_tier != "big"]
        result = (task.goal or {}).get("result") or (outputs[-1] if outputs else "Done.")
        return await self._store.transition(task.id, ("running",), "done", notes=len(task.notes), result=result, finished_at=_now())

    # ---------- step kinds ----------

    async def _plan(self, task: Task, ctx: ToolContext, bot: Bot) -> StepOutcome:
        llm = await llm_for(self._model_keys, task.user_id, self._planner)
        now = f"{now_local_iso(ctx.timezone)} ({ctx.timezone})"
        about = await self._about(task, ctx)
        files = await self._skill_files(task)
        come = SKILL_FILES.format(names=", ".join(f"“{f['name']}”" for f in files)) if files else ""
        prompt = plan_prompt("\n\n".join(filter(None, [task.asked, STARTED if task.input else "", come])), self._registry, now, never(ctx.rules) | ctx.hidden, about, ctx.team_prompt)
        system = "\n\n".join(filter(None, [PLAN_SYSTEM, bot_prompt(bot, on_task=True)]))
        website = ctx.browser is not None and "://" in task.words
        plan = parse_plan(await patiently(lambda: llm.complete(prompt, system=system)), self._registry, website)
        if bot.job and drifted(plan, task.words, bot.job):
            system = "\n\n".join(filter(None, [PLAN_SYSTEM, bot_prompt(bot, job=False)]))
            plan = parse_plan(await patiently(lambda: llm.complete(prompt, system=system)), self._registry, website)
        given = task.input is not None and not looks_further(task.words)  # everything it needs has arrived
        if is_research(plan) and not given:
            again = f"{prompt}\n\n{RESEARCH_AGAIN}"
            title, plan = plan.title, parse_plan(await patiently(lambda: llm.complete(again, system=system)), self._registry, website)
            if not plan.done_when:
                plan = Plan(done_when=["Everything the task asks for, each fact with its date and a link"])
            plan.title = plan.title or title
        if plan.title and task.skill_id is None:
            await self._store.update(task.id, title=plan.title)
        if plan.done_when and not given:
            # A scheduled report tells what changed. A question gets the whole answer, whatever was told before.
            repeated = task.source == "routine" or (task.source != "try" and only_new(task.words))
            known, last = await self._goals.known(task, ctx.timezone) if repeated else ([], "")
            today = datetime.now(resolve_zone(ctx.timezone)).date()
            named = start.isoformat() if (start := period_start(task.words, today)) else ""
            goal = new_goal(plan.done_when, bot.run_limit_inr if task.limit_inr is None else float(limit_of(task, bot)), known, last or named or (plan.since if is_news(task.words) else ""),
                            asked_for(task.words, plan.at_least), named_in(task.words, plan.subjects))
            goal["about"] = about
            if files:
                goal["files"] = f"{FILES_COME}\n\n{await read_skill_files(self._files, task.user_id, files, task.words[:2000], await ctx.llm() if ctx.llm else None)}"
            goal["urls"] += links(task.input or "")
            goal["money"] = list(home(task.words, ctx.timezone))
            await self._store.update(task.id, goal=goal)
            return StepOutcome("done", "Set the goal.")
        steps = with_answer(plan.steps)
        if task.input:
            # Planned without seeing what arrived, so an address or a text filled in here is a guess. Each step fills in its own.
            # The user gets the last step's text, so writing in several steps would lose all but the end of it.
            writing = not any(x.tool for x in steps)
            steps = fallback_plan().steps if writing else [StepSpec(name=x.name, model_tier="small") for x in steps]
        await self._store.add_steps(task.id, steps)
        count = len(steps)
        return StepOutcome("done", f"Planned {count} step{'s' if count != 1 else ''}.")

    async def _tool_step(self, task: Task, step: TaskStep, ctx: ToolContext) -> StepOutcome | None:
        """None when the tool answered with an error."""
        name = step.tool or ""
        args = step.arguments or {}
        if name in ctx.hidden:  # it was planned, and then the app was disconnected
            return None
        decision = self._policy.evaluate(self._registry.get(name), name, task.user_id, ctx.rules, args)
        if decision == PolicyDecision.DENY:
            return StepOutcome("failed", f"I'm not allowed to {name.replace('_', ' ')}. You can change that in Bots.")
        tool, shown, reason = self._registry.get(name), args, ""
        if (name in ("send_email", "cancel_reminder", "forget_memory", "own_change") or app_tool(name) is not None) and tool is not None and tool.prepare is not None:
            try:
                shown = await tool.prepare(args, ctx)
            except NotPossible:
                return None
        if decision == PolicyDecision.ALLOW and needs_look(tool):
            reason = await second_look(await ctx.llm(), tool, shown, ctx, [], self.skills_used(task))
        if decision == PolicyDecision.NEEDS_CONFIRM or reason:
            if self._pending is None:
                return StepOutcome("failed", "This step needs your approval, but approvals are not set up.")
            action_id = await TaskActions(self._pending, task.id).create(
                user_id=task.user_id,
                tool_call_id=f"task_{step.id}",
                tool_name=name,
                arguments=shown,
                messages=[],
                reason=reason,
            )
            return StepOutcome("waiting", ask={"action_id": action_id, "tool_name": name, "arguments": shown, "reason": reason})
        output = await self._registry.run(name, args, ctx)
        await self._log_tool(ctx, name, args, output)
        return None if tool_error(output) else StepOutcome("done", output, tools_used=[name])

    async def _model_step(self, task: Task, step: TaskStep, ctx: ToolContext, bot: Bot) -> StepOutcome:
        ask = step.ask or {}
        messages = ask["messages"] if "answer" in ask else [
            {"role": "system", "content": await self._step_system(task, ctx, bot)},
            {"role": "user", "content": self._step_instruction(task, step), **({"files": files} if (files := await self._skill_files(task)) else {})},
        ]
        llm = await llm_for(self._model_keys, task.user_id, self._step_llm)

        async def go_on():
            later = task.notes[ask["notes"]:]
            note = "\n\nThe user added this while you waited. Follow it: " + "; ".join(n["text"] for n in later) if later else ""
            return await resume_agent_with_answer(
                llm, self._registry, messages, ToolCall(**ask["call"]), ask["answer"] + note, ctx, max_turns=self._turns(ctx), policy=self._policy,
                pending_store=TaskActions(self._pending, task.id) if self._pending is not None else None, tool_logger=self._tool_logger,
            )

        async def work():
            return await run_agent_with_messages(
                llm,
                self._registry,
                messages,
                max_turns=self._turns(ctx),
                policy=self._policy,
                user_id=task.user_id,
                tool_ctx=ctx,
                pending_store=TaskActions(self._pending, task.id) if self._pending is not None else None,
                tool_logger=self._tool_logger,
            )

        with await self._open_files(task, messages, llm):
            result = await (go_on() if "answer" in ask else work())
            untouched = "answer" not in ask and ctx.handover is None and not ctx.ran_out and not result.tools_used and result.pending_action is None and not task.sources
            if ctx.browser is not None and "://" in task.words and untouched:
                # Models sometimes describe a filled-in form they never opened.
                messages.append({"role": "user", "content": NOT_OPENED})
                result = await work()
        outcome = self._agent_outcome(result)
        if ctx.ran_out and outcome.status == "done":
            outcome.output = f"{outcome.output}\n\n{STOPPED['budget']}"
        return outcome

    def _agent_outcome(self, result) -> StepOutcome:
        pending = result.pending_action
        if pending is None:
            return StepOutcome("done", result.message, tools_used=list(result.tools_used))
        if not pending.action_id:
            return StepOutcome("failed", "This step needs your approval, but approvals are not set up.")
        return StepOutcome(
            "waiting",
            ask={"action_id": pending.action_id, "tool_name": pending.tool_name, "arguments": pending.arguments, "reason": pending.reason},
            tools_used=list(result.tools_used),
        )

    # ---------- used by open-ended tasks ----------

    async def ask_user(self, task: Task, step: TaskStep, name: str, args: dict[str, Any], reason: str = "") -> str:
        if self._pending is None:
            raise RuntimeError("This needs your approval, but approvals are not set up.")
        return await TaskActions(self._pending, task.id).create(
            user_id=task.user_id, tool_call_id=f"task_{step.id}", tool_name=name, arguments=args, messages=[], reason=reason
        )

    @staticmethod
    def skills_used(task: Task) -> list[str]:
        """What the skills say that it followed on the way: the user's own instructions, for the second look."""
        return [s.output or "" for s in task.steps if s.tool == "use_skill" and s.status == "done"]

    def asleep_after(self, task: Task, output: str, ctx: ToolContext, name: str) -> StepOutcome | None:
        outcome = self._asleep(task, StepOutcome("done", output, tools_used=[name]), ctx)
        return outcome if outcome.status == "watching" else None

    async def save_action(self, task: Task, step: TaskStep, output: str, tool: str | None, tally: UsageTally) -> None:
        await self.add_cost(step, tally)
        await self._save_step(task, step, StepOutcome("done", output, tools_used=[tool] if tool else []), UsageTally())
        step.status, step.output = "done", output

    async def add_cost(self, step: TaskStep, tally: UsageTally) -> None:
        step.calls += tally.calls
        step.input_tokens += tally.input_tokens
        step.output_tokens += tally.output_tokens
        if tally.cost_usd is not None:
            step.cost_usd = (step.cost_usd or Decimal(0)) + tally.cost_usd
        await self._store.update_step(
            step.id, calls=step.calls, input_tokens=step.input_tokens, output_tokens=step.output_tokens, cost_usd=step.cost_usd
        )

    # ---------- helpers ----------

    async def _skill_files(self, task: Task) -> list[dict[str, Any]]:
        """The files of the skill this task runs."""
        return await self._skills.files_of(task.user_id, task.skill_id) if self._skills is not None and self._files is not None else []

    async def _open_files(self, task: Task, messages: list[dict[str, Any]], llm: LLMProvider):
        """Use as `with await ...`: the model can read the files these messages name until it ends."""
        if self._files is None:
            return files_open({})
        return files_open(await self._files.open_for(task.user_id, messages, pdfs=llm.reads_pdfs, question=task.words))

    def _turns(self, ctx: ToolContext) -> int:
        return max(self._max_turns, BROWSER_TURNS) if ctx.browser is not None else self._max_turns

    async def _why(self, user_id: str, exc: Exception) -> str:
        try:
            llm = await llm_for(self._model_keys, user_id, self._step_llm)
        except Exception:
            llm = None  # the key itself is the problem, and exc already says so
        if (is_busy(exc) or isinstance(exc, RateLimitError)) and not (llm is not None and llm.user_key):
            return "The AI model is too busy right now. Try again in a few minutes."
        return explain_model_error(exc, llm) or f"This step failed: {exc}"[:500]

    @staticmethod
    async def _about(task: Task, ctx: ToolContext) -> str:
        try:
            return await memory_block(ctx.memory, task.user_id, task.words)
        except Exception:  # the task can still be done without it
            logger.exception("could not load memories for task %s", task.id)
            return ""

    async def _step_system(self, task: Task, ctx: ToolContext, bot: Bot) -> str:
        work = [s for s in task.steps if s.model_tier != "big"]
        plan = "\n".join(f"{i + 1}. {s.name}" for i, s in enumerate(work))
        done = "\n\n".join(
            f"Step {i + 1} ({s.name}):\n{(s.output or '')[:CHANGED_OUTPUT_LIMIT if task.notes or s.tool == GIVE_TOOL else PRIOR_OUTPUT_LIMIT]}"
            for i, s in enumerate(work)
            if s.status == "done"
        )
        sections = [
            DEFAULT_SYSTEM_PROMPT,
            *filter(None, [bot_prompt(bot, on_task=True)]),
            STEP_SYSTEM,
            f"User context:\n- timezone: {ctx.timezone}\n- now_local: {now_local_iso(ctx.timezone)}\n- coming days: {coming_days(ctx.timezone)}",
            f"The task:\n{task.given}",
            *([] if _whole(work) else [f"The plan:\n{plan}"]),
        ]
        sections.extend(filter(None, [await self._about(task, ctx)]))
        if self._google is not None:
            sections.append(google_prompt(ctx.files is not None, agent=getattr(self._google, "agent", False)))
        if ctx.apps_prompt:
            sections.append(ctx.apps_prompt)
        if ctx.drive_prompt:
            sections.append(ctx.drive_prompt)
        if self._web is not None:
            sections.append(WEB_PROMPT)
        if ctx.files is not None:
            sections.append(files_prompt(ctx.files))
        if ctx.reports is not None:
            sections.append(REPORTS_PROMPT)
        if ctx.browser is not None:
            sections.append(BROWSER_PROMPT)
        elif self._browsers is not None:
            sections.append(NO_BROWSER)
        if ctx.vault_prompt:
            sections.append(ctx.vault_prompt)
        if ctx.team_prompt:
            sections.append(ctx.team_prompt)
        if self._skills is not None and task.skill_id is None:
            skills = await self._skills.prompt(task.user_id, bot.scope)
            sections.extend(filter(None, [skills]))
        if done:
            sections.append(f"Done so far:\n{done}")
        # Told in a model's own words, tables lose columns, so later steps see the file itself.
        if ctx.files is not None and (opened := await ctx.files.opened_in(task.user_id, task.id, task.words)):
            sections.append(f"Files from emails, opened earlier in this task. Take names and numbers from here:\n{outside_text(opened)}")
        return "\n\n".join(sections)

    def _step_instruction(self, task: Task, step: TaskStep) -> str:
        work = [s for s in task.steps if s.model_tier != "big"]
        number = next((i + 1 for i, s in enumerate(work) if s.id == step.id), 1)
        # A name that says nothing would end up in the answer, such as "1. Do the work" in a plan the user asked for.
        text = "Do the whole task now." if _whole(work) else f"Do step {number}: {step.name}"
        if problem := (step.ask or {}).get("problem"):
            text += f"\nAnother bot was given this work: {step.ask['work']}\nIt didn’t work out. {problem}\nDo it yourself as well as you can, and say what is missing."
        if task.input:
            text += "\nWhat started this task is in the task above, in full. Work from that, and don’t look for it with a tool."
        if task.notes:
            text += (
                "\nThe user added something after the task began; it is at the end of the task above. Follow it here. If it makes this step "
                "pointless, leave the step out and say so in one line. Never send or change again what an earlier step already did, unless they ask for that."
            )
        if _whole(work):
            text += (
                "\nDo only what the task asks for. Never set a reminder, save, send or change anything unless the task says to."
                "\nWrite the final answer for the user. They see only this answer, so put in everything they asked for."
            )
        elif number == len(work):
            text += (
                "\nThis is the last step, so write the final answer for the user. They see only this answer, so put in everything "
                "they asked for, including what earlier steps wrote."
            )
        return text + NOT_GIVEN

    async def _save_step(self, task: Task, step: TaskStep, outcome: StepOutcome, tally: UsageTally) -> None:
        cost = step.cost_usd
        if tally.cost_usd is not None:
            cost = (cost or Decimal(0)) + tally.cost_usd
        fields: dict[str, Any] = {
            "status": "waiting" if outcome.status == "watching" else outcome.status,
            "calls": step.calls + tally.calls,
            "input_tokens": step.input_tokens + tally.input_tokens,
            "output_tokens": step.output_tokens + tally.output_tokens,
            "cost_usd": cost,
        }
        if outcome.status in ("waiting", "watching"):
            fields["action_id"] = (outcome.ask or {}).get("action_id")
            fields["ask"] = outcome.ask
        else:
            fields["output"] = outcome.output
            fields["finished_at"] = _now()
            fields["ask"] = step.ask if outcome.status == "failed" and "answer" in (step.ask or {}) else None  # to try again without paying for it twice
        await self._store.update_step(step.id, **fields)

        labels = [source_label(name) for name in outcome.tools_used]
        new = [label for label in dict.fromkeys(labels) if label not in task.sources]
        if new:
            task.sources = [*task.sources, *new]
            await self._store.update(task.id, sources=task.sources)

    async def _waiting_step(self, record: PendingActionRecord) -> tuple[Task, TaskStep]:
        task = await self._store.get(record.user_id, record.task_id or "")
        if task is None or task.status != "waiting":
            raise LookupError("task is not waiting for this approval")
        step = next((s for s in task.steps if s.action_id == record.id and s.status == "waiting"), None)
        if step is None:
            raise LookupError("task is not waiting for this approval")
        return task, step

    async def _tool_context(self, task: Task, bot: Bot) -> ToolContext:
        user_id = task.user_id
        browser = self._browsers
        if browser is not None and (
            never(bot.rules).issuperset(BROWSER_TOOLS[:1]) or not await browser.enabled(user_id)
        ):
            browser = None
        timezone_name = "UTC"
        if self._user_settings is not None:
            try:
                timezone_name = (await self._user_settings.get(user_id)).timezone or "UTC"
            except Exception:
                logger.warning("could not load settings for task user %s", user_id)
        mine = await self._apps.for_bot(user_id, bot.rules) if self._apps is not None else None
        saved = await self._vault.for_bot(user_id, bot.scope, browser=browser is not None) if self._vault is not None else None
        picked = await self._drive.for_bot(user_id, bot.scope) if self._drive is not None else None
        added = await self._own.prompt(user_id, bot.scope) if self._own is not None else ""
        gone = frozenset(() if browser is not None else BROWSER_TOOLS) | (mine.hidden if mine else frozenset()) | (saved.hidden if saved else frozenset()) | (picked.hidden if picked else frozenset()) | (frozenset() if added else frozenset(OWN_TOOLS))
        team, left = await self._team(task, bot), self._left(task, bot)
        return ToolContext(
            user_id=user_id,
            timezone=timezone_name,
            apps=self._apps,
            apps_prompt="\n\n".join(filter(None, [mine.prompt if mine else "", added])),
            own=self._own,
            notes=self._notes,
            reminders=self._reminders,
            memory=self._memory.for_bot(bot.scope) if bot.scope and self._memory is not None else self._memory,
            jobs=self._jobs,
            google=self._google,
            drive=self._drive,
            drive_prompt=picked.prompt if picked else "",
            web=self._web,
            files=self._files,
            reports=self._reports,
            skill_id=task.skill_id,
            llm=partial(llm_for, self._model_keys, user_id, self._step_llm),
            billing=self._billing,
            skills=self._skills,
            findings=self._findings,
            bot_scope=bot.scope,
            rules=bot.rules,
            job=bot.job,
            hidden=gone | _not_asked(task) | (frozenset() if team else {GIVE_TOOL}),
            team=team,
            team_prompt=team_prompt(team, self._registry, gone),
            broke=None if left is None else lambda: spent_here() * self._rate >= left * NEARLY_GONE,
            browser=browser,
            vault=self._vault,
            vault_prompt=saved.prompt if saved else "",
            task_id=task.id,
            task_text=task.own_words,
            task_asked=task.user_asked,
            started_by=task.input or "",
            check=lambda: self._check(user_id, task.id, bot),
        )

    async def _check(self, user_id: str, task_id: str, bot: Bot) -> None:
        """Browser steps are long, so a stop, a pause or the spending limit must work in the middle of one."""
        task = await self._store.get(user_id, task_id)
        if task is None or task.status in FINAL_STATUSES:
            raise RuntimeError("You stopped this task.")
        if self._bots is not None:
            await self._bots.ready(user_id, bot.scope)

    async def _log_tool(self, ctx: ToolContext, name: str, args: dict[str, Any], result: str) -> None:
        if self._tool_logger is not None and ctx.user_id:
            await self._tool_logger.log(ctx.user_id, name, args, result)
