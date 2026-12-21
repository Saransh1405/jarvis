"""The token benchmark harness: seeding, auto-approval, token counting and checks."""

import json

import pytest

from jarvis_ai.bench.__main__ import main as bench_main
from jarvis_ai.bench.harness import load_cases, run_case, summarize
from jarvis_ai.bench.stub import EstimatingStub
from jarvis_ai.llm.agent_types import AgentTurn, ToolCall
from jarvis_ai.llm.stub import StubLLMProvider
from jarvis_ai.llm.usage import TokenUsage
from jarvis_ai.observability.usage_meter import InMemoryUsageMeter

CASE = {
    "id": "note-save",
    "group": "notes",
    "request": "Save a note: the wifi password is on the fridge.",
    "seed": {"notes": ["an old wifi note that must not count"]},
    "checks": [{"kind": "note_contains", "contains": "fridge"}],
}


class Scripted(StubLLMProvider):
    """Plans with `plan`, answers agent turns from `turns`, reports fixed tokens per call."""

    def __init__(self, model: str, plan: dict | None = None, turns: list[AgentTurn] | None = None):
        super().__init__(model=model)
        self._plan, self._turns = plan, list(turns or [])

    async def complete(self, message, system=None):
        await self._record_usage("complete", TokenUsage(input_tokens=300, output_tokens=60))
        return json.dumps(self._plan or {})

    async def agent_turn(self, messages, tools):
        await self._record_usage("agent_turn", TokenUsage(input_tokens=1000, output_tokens=40))
        return self._turns.pop(0) if self._turns else AgentTurn(text="Saved it.")


def save_call() -> AgentTurn:
    return AgentTurn(tool_calls=[ToolCall(id="c1", name="save_note", arguments={"content": "wifi password is on the fridge"})])


@pytest.mark.asyncio
async def test_naive_mode_auto_approves_and_counts_every_call() -> None:
    meter = InMemoryUsageMeter()
    big = Scripted("big", turns=[save_call(), AgentTurn(text="Saved your note.")])
    big.meter = meter
    r = await run_case(CASE, "naive", big, big, meter, "t1")

    assert r.passed, r
    assert r.approvals == 1
    assert (r.calls, r.input_tokens, r.output_tokens) == (2, 2000, 80)


@pytest.mark.asyncio
async def test_tasks_mode_runs_a_planned_tool_step_with_no_model() -> None:
    meter = InMemoryUsageMeter()
    plan = {"title": "Save wifi note", "steps": [{"name": "Save the note", "tool": "save_note", "arguments": {"content": "wifi password is on the fridge"}}]}
    big, small = Scripted("big", plan=plan), Scripted("small")
    big.meter = small.meter = meter
    r = await run_case(CASE, "tasks", big, small, meter, "t1")

    assert r.passed, r
    assert r.approvals == 1
    assert (r.calls, r.tokens) == (1, 360)  # only the planner was called
    assert [s["tier"] for s in r.task["steps"]] == ["big", "none"]


@pytest.mark.asyncio
async def test_seeded_notes_do_not_satisfy_note_checks() -> None:
    meter = InMemoryUsageMeter()
    lazy = Scripted("big", turns=[AgentTurn(text="Done!")])
    lazy.meter = meter
    case = {**CASE, "checks": [{"kind": "note_contains", "contains": "old wifi"}]}
    r = await run_case(case, "naive", lazy, lazy, meter, "t2")

    assert not r.passed


@pytest.mark.asyncio
async def test_cases_from_other_runs_are_kept_apart() -> None:
    meter = InMemoryUsageMeter()
    a, b = Scripted("a"), Scripted("b")
    a.meter = b.meter = meter
    first = await run_case(CASE, "naive", a, a, meter, "run1")
    second = await run_case(CASE, "naive", b, b, meter, "run2")
    assert first.calls == second.calls == 1
    s = summarize([first, second])
    assert s["naive"]["tokens"] == first.tokens + second.tokens


def test_all_cases_are_well_formed() -> None:
    cases = load_cases()
    assert len(cases) == 20
    assert len({c["id"] for c in cases}) == 20
    kinds = {"answer_contains", "answer_not_contains", "note_contains", "reminder_exists", "reminder_missing", "memory_contains", "memory_missing"}
    for c in cases:
        assert c["request"].strip() and c["checks"], c["id"]
        assert all(ch["kind"] in kinds for ch in c["checks"]), c["id"]


@pytest.mark.asyncio
async def test_stub_dry_run_writes_a_report(tmp_path) -> None:
    out = tmp_path / "r.json"
    assert await bench_main(["--stub", "--only", "calculator", "--out", str(out)]) == 0
    data = json.loads(out.read_text())
    assert data["meta"]["estimated_tokens"] is True
    assert data["summary"]["naive"]["cases"] == 3 and data["summary"]["tasks"]["cases"] == 3
    assert all(c["tokens"] > 0 for c in data["cases"])


def test_estimating_stub_is_a_stub() -> None:
    assert EstimatingStub("x").name == "stub"
