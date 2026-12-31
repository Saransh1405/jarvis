"""One bot gives part of its work to another. The first task sleeps while the other bot's task runs, then goes on with the answer."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import uuid4

from jarvis_ai.bots import Bot
from jarvis_ai.policy.rules import never
from jarvis_ai.tasks.models import FINAL_STATUSES, Task, TaskStep
from jarvis_ai.tools.outside import inside, outside_text
from jarvis_ai.tools.team_tools import GIVE_TOOL

TEAM_LABEL = "Your other bots"  # in a task's sources once it gave work away
MAX_HANDOVERS = 3  # for one request
SHARE = Decimal("0.7")  # of what is left goes to the helper; the rest is for writing the answer
LEAST_INR = Decimal(1)  # a helper can't do much with less
ANSWER_LIMIT = 12_000
JOB_SHOWN = 200

# What a bot can use, for the one that picks: a tool that stands for it, and its name.
_ABILITIES = (
    ("web_search", "the web"),
    ("browser_open", "a web browser"),
    ("search_email", "Gmail"),
    ("list_calendar_events", "the calendar"),
)


def limit_of(task: Task, bot: Bot) -> Decimal:
    """Rupees the whole request may cost. A helper has its share of that, and its own limit still holds."""
    own = Decimal(bot.run_limit_inr)
    return own if task.limit_inr is None else min(own, Decimal(task.limit_inr))


def share_of(left: Decimal) -> Decimal:
    return (max(left, Decimal(0)) * SHARE).quantize(Decimal("0.01"))


def team_prompt(team: list[Bot], registry, hidden: frozenset[str]) -> str:
    """hidden = tools that no bot of this user has, such as a browser the plan doesn't include."""
    if not team:
        return ""
    lines = []
    for bot in team:
        off = never(bot.rules) | hidden
        can = [name for tool, name in _ABILITIES if registry.get(tool) is not None and tool not in off]
        job = " ".join(bot.job.split())
        job = job if len(job) <= JOB_SHOWN else job[:JOB_SHOWN].rstrip() + "…"
        lines.append(f"- {bot.name}: {job or 'no job written down'}{'' if job.endswith(('.', '…')) else '.'} Can use: {', '.join(can) or 'no outside services'}")
    return (
        f"The user's other bots, for {GIVE_TOOL}:\n" + "\n".join(lines) + "\n"
        "When the user names one of them for some of the work, give it that work. Otherwise give a part away only when it is clearly that bot's job "
        "and not yours. Do everything else yourself, and always write the final answer yourself."
    )


def handover_ask(task: Task, given: dict[str, Any]) -> dict[str, Any]:
    """What the sleeping step remembers. The id is chosen now, so a run that starts again can't give the same work twice."""
    return {
        "tool_name": GIVE_TOOL,
        "arguments": {"bot": given["bot"], "work": given["work"]},
        "bot_id": given["bot_id"],
        "child_id": str(uuid4()),
        "notes": len(task.notes),
        **{k: given[k] for k in ("messages", "call") if k in given},  # the model gave it in the middle of a step
    }


def is_handover(step: TaskStep | None) -> bool:
    return step is not None and (step.ask or {}).get("tool_name") == GIVE_TOOL


def _answer(name: str, child: Task | None) -> str:
    if child is None:
        return f"Error: {name} was deleted before it finished."
    if child.status == "done":
        text = child.result or "Done."
        cut = "\n(The rest was cut off.)" if len(text) > ANSWER_LIMIT else ""
        return f"{name} finished. Its answer:\n{outside_text(text[:ANSWER_LIMIT] + cut)}"
    why = child.error or child.result or "it stopped."
    said = f"Error: {name} didn’t finish: {why}"
    done = [s.output for s in child.steps if s.status == "done" and s.output and s.model_tier != "big"]
    notes = (child.goal or {}).get("notes") or done[-1:]
    if notes:
        found = "\n\n".join(inside(n) or n for n in notes)[:ANSWER_LIMIT]
        said += f"\nWhat it had so far:\n{outside_text(found)}"
    if child.status == "cancelled":
        said += "\nThe user stopped it, so don’t start that work again."
    return said


async def take_back(store, dispatch: Callable[[Task], Awaitable[None]], parent: Task, child: Task | None) -> None:
    """The helper is done, or won't be. Its answer and its cost go to the step that waited, and the first task carries on."""
    step = parent.waiting_step()
    if parent.status != "watching" or not is_handover(step):
        return
    assert step is not None
    ask = step.ask or {}
    text = _answer(ask["arguments"]["bot"], child)
    fields: dict[str, Any] = {"ask": None}
    if child is not None and child.cost_usd is not None:  # so the first task's cost is that of the whole request
        fields["cost_usd"] = (step.cost_usd or Decimal(0)) + child.cost_usd
    if "messages" in ask:  # the model goes on where it was
        fields |= {"status": "pending", "ask": {**ask, "answer": text}}
    elif parent.goal is None and text.startswith("Error:"):  # it was planned as this one call, so now the first bot does the step itself
        fields |= {"status": "pending", "model_tier": "small", "tool": None, "arguments": None, "ask": {"tool_name": GIVE_TOOL, "problem": text, "work": ask["arguments"]["work"]}}
    else:
        fields |= {"status": "done", "output": text, "finished_at": datetime.now(timezone.utc)}
    await store.update_step(step.id, **fields)
    if await store.transition(parent.id, ("watching",), "queued"):
        await dispatch(parent)


async def report_back(store, dispatch: Callable[[Task], Awaitable[None]], child: Task | None) -> None:
    """Call it whenever a task may have ended. It wakes the task that waits for it, if there is one."""
    if child is None or child.parent_id is None or child.status not in FINAL_STATUSES:
        return
    parent = await store.get(child.user_id, child.parent_id)
    step = parent.waiting_step() if parent is not None else None
    if parent is not None and is_handover(step) and step.ask["child_id"] == child.id:
        await take_back(store, dispatch, parent, child)
