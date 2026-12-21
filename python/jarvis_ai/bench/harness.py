"""Token benchmark: run the same requests through two agent designs and compare cost.

naive  One model (LLM_MODEL) with every tool, in a single agent loop. This is the
       "one big model does everything" design the USP is measured against.
tasks  The background task runner: the big model plans once, steps run on
       LLM_SMALL_MODEL or as a tool with no model at all.

Every case runs against fresh in-memory stores, so cases can't affect each other and
no database is needed. Approvals are granted automatically: the benchmark measures
tokens, not the approval flow. Tokens and cost come from the same meter the product
uses (llm_usage), filtered to one synthetic user per case.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from jarvis_ai.actions.memory import InMemoryPendingActionsStore
from jarvis_ai.jobs.memory import InMemoryJobQueue
from jarvis_ai.llm.agent_types import ToolCall
from jarvis_ai.llm.base import DEFAULT_SYSTEM_PROMPT, LLMProvider
from jarvis_ai.llm.usage import usage_scope
from jarvis_ai.memory.store import InMemoryMemoryStore
from jarvis_ai.notes.memory import InMemoryNotesStore
from jarvis_ai.observability.usage_meter import InMemoryUsageMeter
from jarvis_ai.orchestrator.agent_loop import resume_agent_after_approval, run_agent_with_messages
from jarvis_ai.policy.engine import PolicyEngine
from jarvis_ai.reminders.memory import InMemoryRemindersStore
from jarvis_ai.tasks import InlineDispatcher, InMemoryTasksStore, TaskRunner, TaskService
from jarvis_ai.tools.context import ToolContext
from jarvis_ai.tools.registry import build_default_registry
from jarvis_ai.user_settings.formatting import now_local_iso

CASES_FILE = Path(__file__).with_name("cases.json")
MODES = ("naive", "tasks")
MAX_APPROVALS = 6
TIMEZONE = "Asia/Kolkata"


# ---------- cases ----------


def load_cases(only: list[str] | None = None) -> list[dict[str, Any]]:
    cases = json.loads(CASES_FILE.read_text())["cases"]
    if only:
        wanted = set(only)
        cases = [c for c in cases if c["id"] in wanted or c.get("group") in wanted]
    return cases


@dataclass
class World:
    """Fresh stores for one case."""

    user_id: str
    notes: InMemoryNotesStore = field(default_factory=InMemoryNotesStore)
    reminders: InMemoryRemindersStore = field(default_factory=InMemoryRemindersStore)
    memory: InMemoryMemoryStore = field(default_factory=InMemoryMemoryStore)
    jobs: InMemoryJobQueue = field(default_factory=InMemoryJobQueue)
    pending: InMemoryPendingActionsStore = field(default_factory=InMemoryPendingActionsStore)
    seeded_notes: set[str] = field(default_factory=set)

    def ctx(self) -> ToolContext:
        return ToolContext(
            user_id=self.user_id, timezone=TIMEZONE, notes=self.notes,
            reminders=self.reminders, memory=self.memory, jobs=self.jobs,
        )


async def seed(world: World, case: dict[str, Any]) -> None:
    s = case.get("seed") or {}
    for text in s.get("notes", []):
        world.seeded_notes.add(await world.notes.create(world.user_id, text))
    now = datetime.now(timezone.utc)
    for r in s.get("reminders", []):
        await world.reminders.create(
            world.user_id, r["message"], now + timedelta(hours=r["in_hours"]), timezone=TIMEZONE
        )
    for fact in s.get("memories", []):
        await world.memory.add_fact(world.user_id, fact, source="seed")


# ---------- checks ----------


async def run_checks(world: World, case: dict[str, Any], answer: str) -> list[dict[str, Any]]:
    answer_l = (answer or "").lower()
    # Only notes written during the run count; seeded notes would pass note checks for free.
    notes = " | ".join(
        n.content for n in await world.notes.list_recent(world.user_id, limit=50) if n.id not in world.seeded_notes
    ).lower()
    reminders = [r.message.lower() for r in await world.reminders.list_for_user(world.user_id)]
    memories = " | ".join(m.content for m in await world.memory.list(world.user_id, limit=100)).lower()
    out = []
    for check in case.get("checks", []):
        kind = check["kind"]
        value = str(check.get("contains", "")).lower()
        if kind == "answer_contains":
            if "all" in check:
                ok = all(x.lower() in answer_l for x in check["all"])
            else:
                ok = any(x.lower() in answer_l for x in check["any"])
        elif kind == "answer_not_contains":
            ok = bool(answer_l) and not any(x.lower() in answer_l for x in check["none"])
        elif kind == "note_contains":
            ok = value in notes
        elif kind == "reminder_exists":
            ok = any(value in r for r in reminders)
        elif kind == "reminder_missing":
            ok = not any(value in r for r in reminders)
        elif kind == "memory_contains":
            ok = value in memories
        elif kind == "memory_missing":
            ok = value not in memories
        else:
            raise ValueError(f"unknown check kind {kind!r} in case {case['id']}")
        out.append({**check, "ok": ok})
    return out


# ---------- the two designs ----------


def _system(ctx: ToolContext) -> str:
    return (
        f"{DEFAULT_SYSTEM_PROMPT}\n\nUser context:\n- timezone: {ctx.timezone}\n"
        f"- now_local: {now_local_iso(ctx.timezone)}"
    )


async def run_naive(llm: LLMProvider, world: World, request: str) -> tuple[str, int]:
    registry, policy, ctx = build_default_registry(), PolicyEngine(), world.ctx()
    messages = [{"role": "system", "content": _system(ctx)}, {"role": "user", "content": request}]
    with usage_scope("bench_naive", user_id=world.user_id, conversation_id=None, task_id=None):
        result = await run_agent_with_messages(
            llm, registry, messages, policy=policy, user_id=world.user_id,
            tool_ctx=ctx, pending_store=world.pending,
        )
        approvals = 0
        while result.pending_action is not None and approvals < MAX_APPROVALS:
            approvals += 1
            record = await world.pending.get_for_user(result.pending_action.action_id, world.user_id)
            if record is None:
                break
            result = await resume_agent_after_approval(
                llm, registry, list(record.messages),
                ToolCall(id=record.tool_call_id, name=record.tool_name, arguments=record.arguments),
                ctx, policy=policy, pending_store=world.pending,
            )
    return result.message or "", approvals


async def run_tasks(planner: LLMProvider, small: LLMProvider, world: World, request: str) -> tuple[str, int, dict]:
    store = InMemoryTasksStore()
    runner = TaskRunner(
        store, planner_llm=planner, step_llm=small, registry=build_default_registry(),
        pending_actions=world.pending, notes=world.notes, reminders=world.reminders,
        memory=world.memory, jobs=world.jobs,
    )
    dispatch = InlineDispatcher(runner)
    service = TaskService(store, runner, world.pending, dispatch)
    task = await service.create(world.user_id, request)
    await dispatch.drain()
    task = await service.get(world.user_id, task.id)
    approvals = 0
    while task.status == "waiting" and approvals < MAX_APPROVALS:
        step = task.waiting_step()
        if step is None or not step.action_id:
            break
        approvals += 1
        await service.approve_action(step.action_id, world.user_id)
        await dispatch.drain()
        task = await service.get(world.user_id, task.id)
    shape = {
        "status": task.status,
        "steps": [{"name": s.name, "tier": s.model_tier, "tool": s.tool, "status": s.status, "tokens": s.tokens} for s in task.steps],
    }
    return task.result or task.error or "", approvals, shape


# ---------- running and reporting ----------


@dataclass
class CaseResult:
    id: str
    group: str
    mode: str
    passed: bool
    checks: list[dict[str, Any]]
    answer: str
    calls: int = 0
    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = 0.0
    unpriced_calls: int = 0
    approvals: int = 0
    seconds: float = 0.0
    error: str | None = None
    task: dict | None = None

    @property
    def tokens(self) -> int:
        return self.input_tokens + self.output_tokens


def _usage_for(meter: InMemoryUsageMeter, user_id: str) -> dict[str, Any]:
    events = [e for e in meter.events if e.scope.user_id == user_id]
    known = [e.cost_usd for e in events if e.cost_usd is not None]
    return {
        "calls": len(events),
        "input_tokens": sum(e.usage.input_tokens for e in events),
        "cached_tokens": sum(e.usage.cached_tokens for e in events),
        "output_tokens": sum(e.usage.output_tokens for e in events),
        "cost_usd": float(sum(known, Decimal(0))) if known else (0.0 if not events else None),
        "unpriced_calls": len(events) - len(known),
    }


async def run_case(case: dict[str, Any], mode: str, big: LLMProvider, small: LLMProvider, meter: InMemoryUsageMeter, run_tag: str) -> CaseResult:
    world = World(user_id=f"bench-{run_tag}-{mode}-{case['id']}")
    await seed(world, case)
    started = time.perf_counter()
    answer, approvals, shape, error = "", 0, None, None
    try:
        if mode == "naive":
            answer, approvals = await run_naive(big, world, case["request"])
        else:
            answer, approvals, shape = await run_tasks(big, small, world, case["request"])
    except Exception as exc:  # a broken case is a result, not a crash of the whole run
        error = f"{type(exc).__name__}: {exc}"[:400]
    checks = await run_checks(world, case, answer)
    usage = _usage_for(meter, world.user_id)
    return CaseResult(
        id=case["id"], group=case.get("group", ""), mode=mode,
        passed=error is None and all(c["ok"] for c in checks), checks=checks,
        answer=answer[:600], approvals=approvals, seconds=round(time.perf_counter() - started, 2),
        error=error, task=shape, **usage,
    )


def summarize(results: list[CaseResult]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for mode in MODES:
        rows = [r for r in results if r.mode == mode]
        if not rows:
            continue
        costs = [r.cost_usd for r in rows if r.cost_usd is not None]
        out[mode] = {
            "cases": len(rows),
            "passed": sum(r.passed for r in rows),
            "tokens": sum(r.tokens for r in rows),
            "input_tokens": sum(r.input_tokens for r in rows),
            "cached_tokens": sum(r.cached_tokens for r in rows),
            "output_tokens": sum(r.output_tokens for r in rows),
            "calls": sum(r.calls for r in rows),
            "cost_usd": round(sum(costs), 6),
            "unpriced_calls": sum(r.unpriced_calls for r in rows),
            "tokens_per_case": round(sum(r.tokens for r in rows) / len(rows)),
        }
    if "naive" in out and "tasks" in out and out["naive"]["tokens"]:
        out["tasks_vs_naive"] = {
            "token_change_pct": round(100 * (out["tasks"]["tokens"] - out["naive"]["tokens"]) / out["naive"]["tokens"], 1),
            "cost_change_pct": round(100 * (out["tasks"]["cost_usd"] - out["naive"]["cost_usd"]) / out["naive"]["cost_usd"], 1)
            if out["naive"]["cost_usd"] else None,
        }
    return out


def report(results: list[CaseResult], meta: dict[str, Any]) -> dict[str, Any]:
    return {"meta": meta, "summary": summarize(results), "cases": [asdict(r) | {"tokens": r.tokens} for r in results]}


def table(results: list[CaseResult]) -> str:
    """Plain-text side-by-side table for the terminal."""
    by_id: dict[str, dict[str, CaseResult]] = {}
    for r in results:
        by_id.setdefault(r.id, {})[r.mode] = r
    lines = [f"{'case':<24}{'naive tok':>11}{'ok':>4}{'tasks tok':>11}{'ok':>4}{'change':>9}"]
    for cid, modes in by_id.items():
        n, t = modes.get("naive"), modes.get("tasks")
        change = f"{100 * (t.tokens - n.tokens) / n.tokens:+.0f}%" if n and t and n.tokens else ""
        lines.append(
            f"{cid:<24}{(n.tokens if n else ''):>11}{('y' if n and n.passed else 'n' if n else ''):>4}"
            f"{(t.tokens if t else ''):>11}{('y' if t and t.passed else 'n' if t else ''):>4}{change:>9}"
        )
    return "\n".join(lines)
