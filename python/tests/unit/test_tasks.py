"""Tasks v1: planning, step execution, token accounting, approvals, cancel and retry."""

import json
import time

import pytest
from fastapi.testclient import TestClient

from jarvis_ai.actions.memory import InMemoryPendingActionsStore
from jarvis_ai.llm.agent_types import AgentTurn, ToolCall
from jarvis_ai.llm.stub import StubLLMProvider
from jarvis_ai.llm.usage import TokenUsage
from jarvis_ai.notes.memory import InMemoryNotesStore
from jarvis_ai.observability.usage_meter import InMemoryUsageMeter
from jarvis_ai.tasks import InlineDispatcher, InMemoryTasksStore, TaskConflict, TaskRunner, TaskService
from jarvis_ai.tasks.planner import parse_plan, plan_prompt
from jarvis_ai.tools.registry import build_default_registry
from jarvis_ai.tools.set_reminder import _parse_due_at

USER = "user-a"


class FakeLLM(StubLLMProvider):
    """Planner returns `plan`; agent turns come from `turns`, then the stub's echo.
    Every call reports tokens so the meter and step tallies can be checked."""

    def __init__(self, plan: dict | str | None = None, turns: list[AgentTurn] | None = None, fail_steps: int = 0):
        super().__init__()
        self._plan = plan
        self._turns = list(turns or [])
        self._fail_steps = fail_steps
        self.plan_calls = 0

    async def complete(self, message, system=None):
        self.plan_calls += 1
        await self._record_usage("complete", TokenUsage(input_tokens=100, output_tokens=20))
        return self._plan if isinstance(self._plan, str) else json.dumps(self._plan or {})

    async def agent_turn(self, messages, tools):
        if self._fail_steps:
            self._fail_steps -= 1
            raise RuntimeError("model is down")
        await self._record_usage("agent_turn", TokenUsage(input_tokens=50, output_tokens=10))
        if self._turns:
            return self._turns.pop(0)
        return await super().agent_turn(messages, tools)


def make_service(llm: FakeLLM, meter: InMemoryUsageMeter | None = None):
    llm.meter = meter
    store = InMemoryTasksStore()
    pending = InMemoryPendingActionsStore()
    notes = InMemoryNotesStore()
    runner = TaskRunner(
        store,
        planner_llm=llm,
        registry=build_default_registry(),
        pending_actions=pending,
        notes=notes,
    )
    dispatch = InlineDispatcher(runner)
    return TaskService(store, runner, pending, dispatch), dispatch, pending, notes


async def run_task(service: TaskService, dispatch: InlineDispatcher, request: str, user: str = USER):
    task = await service.create(user, request)
    await dispatch.drain()
    return await service.get(user, task.id)


@pytest.mark.asyncio
async def test_calculator_task_runs_without_a_model() -> None:
    llm = FakeLLM()
    service, dispatch, _, _ = make_service(llm)
    task = await run_task(service, dispatch, "calculate 12*12")

    assert task.status == "done"
    assert task.result == "144"
    assert [(s.model_tier, s.tool, s.status) for s in task.steps] == [("none", "calculator", "done")]
    assert task.tokens == 0
    assert llm.plan_calls == 0
    assert task.sources == ["Calculator"]


@pytest.mark.asyncio
async def test_planned_task_runs_each_step_and_counts_tokens() -> None:
    meter = InMemoryUsageMeter()
    llm = FakeLLM(plan={"title": "Sum up my notes", "steps": [{"name": "Read the notes"}, {"name": "Write the summary"}]})
    service, dispatch, _, _ = make_service(llm, meter)
    task = await run_task(service, dispatch, "sum up my last five notes please")

    assert task.status == "done"
    assert task.title == "Sum up my notes"
    assert [s.name for s in task.steps] == ["Plan the work", "Read the notes", "Write the summary"]
    assert [s.model_tier for s in task.steps] == ["big", "small", "small"]
    assert all(s.status == "done" for s in task.steps)
    assert task.result.startswith("Echo: Do step 2: Write the summary")
    assert "last step" in task.result

    plan, read, write = task.steps
    assert (plan.input_tokens, plan.output_tokens, plan.calls) == (100, 20, 1)
    assert (read.tokens, write.tokens) == (60, 60)
    assert task.tokens == 240

    assert {e.scope.task_id for e in meter.events} == {task.id}
    assert [e.scope.step_type for e in meter.events] == ["task_plan", "task_step", "task_step"]


@pytest.mark.asyncio
async def test_unreadable_plan_falls_back_to_one_step() -> None:
    llm = FakeLLM(plan="I think you should do three things.")
    service, dispatch, _, _ = make_service(llm)
    task = await run_task(service, dispatch, "find a dentist nearby")
    assert task.status == "done"
    assert [s.name for s in task.steps] == ["Plan the work", "Do the work"]


@pytest.mark.asyncio
async def test_tool_step_needing_approval_waits_then_runs_on_approve() -> None:
    plan = {"steps": [{"name": "Save the note", "tool": "save_note", "arguments": {"content": "buy milk"}}]}
    service, dispatch, pending, notes = make_service(FakeLLM(plan=plan))
    task = await run_task(service, dispatch, "save a note that says buy milk")

    assert task.status == "waiting"
    step = task.waiting_step()
    assert step is not None and step.ask["tool_name"] == "save_note"
    record = await pending.get_for_user(step.action_id, USER)
    assert record.task_id == task.id
    assert await notes.list_recent(USER) == []

    result = await service.approve_action(step.action_id, USER)
    assert result["task_id"] == task.id
    await dispatch.drain()

    task = await service.get(USER, task.id)
    assert task.status == "done"
    assert len(await notes.list_recent(USER)) == 1
    assert (await pending.get_for_user(step.action_id, USER)).status == "executed"


@pytest.mark.asyncio
async def test_model_step_asking_for_approval_resumes_the_agent() -> None:
    turns = [AgentTurn(tool_calls=[ToolCall(id="call_1", name="save_note", arguments={"content": "rent is due"})])]
    plan = {"steps": [{"name": "Save a note about rent"}]}
    service, dispatch, _, notes = make_service(FakeLLM(plan=plan, turns=turns))
    task = await run_task(service, dispatch, "remember to note the rent")
    assert task.status == "waiting"

    await service.approve_action(task.waiting_step().action_id, USER)
    await dispatch.drain()
    task = await service.get(USER, task.id)

    assert task.status == "done"
    assert task.result.startswith("The answer is")  # the stub's reply after a tool result
    assert len(await notes.list_recent(USER)) == 1
    assert task.steps[1].calls == 2  # the turn that asked, and the turn after approval


@pytest.mark.asyncio
async def test_reject_cancels_the_task() -> None:
    plan = {"steps": [{"name": "Save", "tool": "save_note", "arguments": {"content": "x"}}, {"name": "Then this"}]}
    service, dispatch, _, notes = make_service(FakeLLM(plan=plan))
    task = await run_task(service, dispatch, "save x then something")

    await service.reject_action(task.waiting_step().action_id, USER)
    task = await service.get(USER, task.id)
    assert task.status == "cancelled"
    assert [s.status for s in task.steps] == ["done", "skipped", "pending"]
    assert await notes.list_recent(USER) == []


@pytest.mark.asyncio
async def test_cancel_while_waiting_rejects_the_approval() -> None:
    plan = {"steps": [{"name": "Save", "tool": "save_note", "arguments": {"content": "x"}}]}
    service, dispatch, pending, _ = make_service(FakeLLM(plan=plan))
    task = await run_task(service, dispatch, "save x")
    action_id = task.waiting_step().action_id

    task = await service.cancel(USER, task.id)
    assert task.status == "cancelled"
    assert (await pending.get_for_user(action_id, USER)).status == "rejected"
    with pytest.raises(TaskConflict):
        await service.approve_action(action_id, USER)
    with pytest.raises(TaskConflict):
        await service.cancel(USER, task.id)


@pytest.mark.asyncio
async def test_failed_step_stops_the_task_and_retry_finishes_it() -> None:
    llm = FakeLLM(plan={"steps": [{"name": "Only step"}]}, fail_steps=1)
    service, dispatch, _, _ = make_service(llm)
    task = await run_task(service, dispatch, "do a thing that breaks once")

    assert task.status == "failed"
    assert "model is down" in task.error
    assert task.steps[1].status == "failed"

    await service.retry(USER, task.id)
    await dispatch.drain()
    task = await service.get(USER, task.id)
    assert task.status == "done"
    assert task.error is None
    assert llm.plan_calls == 1  # the plan is not redone


@pytest.mark.asyncio
async def test_users_cannot_see_or_approve_each_others_tasks() -> None:
    plan = {"steps": [{"name": "Save", "tool": "save_note", "arguments": {"content": "x"}}]}
    service, dispatch, _, _ = make_service(FakeLLM(plan=plan))
    task = await run_task(service, dispatch, "save x")

    assert await service.get("user-b", task.id) is None
    assert await service.list("user-b") == []
    assert await service.approve_action(task.waiting_step().action_id, "user-b") is None
    with pytest.raises(LookupError):
        await service.cancel("user-b", task.id)


def test_parse_plan_keeps_known_tools_and_caps_steps() -> None:
    registry = build_default_registry()
    text = "```json\n" + json.dumps(
        {
            "title": "x" * 200,
            "steps": [{"name": "Use a made-up tool", "tool": "launch_rocket", "arguments": {}}]
            + [{"name": f"Step {i}"} for i in range(10)]
            + [{"name": "Add", "tool": "calculator", "arguments": {"expression": "1+1"}}],
        }
    ) + "\n```"
    plan = parse_plan(text, registry)
    assert len(plan.steps) == 6
    assert plan.steps[0].model_tier == "small" and plan.steps[0].tool is None
    assert len(plan.title) <= 80


def test_a_planned_call_with_made_up_arguments_goes_to_the_model() -> None:
    registry = build_default_registry()

    def step(arguments: dict):
        plan = {"steps": [{"name": "Set it", "tool": "set_reminder", "arguments": arguments}]}
        return parse_plan(json.dumps(plan), registry).steps[0]

    assert step({"message": "say hi", "due_at": "2099-01-01T10:00:00Z", "recurrence": "daily"}).tool == "set_reminder"
    assert step({"content": "say hi", "datetime": "2099-01-01 10:00"}).tool is None
    assert step({"message": "say hi"}).tool is None
    assert step({"message": "[insert findings here]", "due_at": "2099-01-01T10:00:00Z"}).tool is None
    assert "due_at (required)" in plan_prompt("remind me", registry)


@pytest.mark.asyncio
async def test_an_error_from_an_approved_tool_is_not_called_done() -> None:
    # Reminders storage is missing, so the tool can only answer with an error.
    plan = {"steps": [{"name": "Remind", "tool": "set_reminder",
                       "arguments": {"message": "x", "due_at": "2099-01-01T10:00:00Z"}}]}
    service, dispatch, _, _ = make_service(FakeLLM(plan=plan))
    task = await run_task(service, dispatch, "remind me")
    await service.approve_action(task.waiting_step().action_id, USER)
    await dispatch.drain()
    task = await service.get(USER, task.id)
    assert task.status == "failed"
    assert task.error == "Reminders storage is not configured."


@pytest.mark.asyncio
async def test_the_model_takes_over_when_a_planned_call_fails() -> None:
    plan = {"steps": [{"name": "Read the note", "tool": "get_note", "arguments": {"note_id": "nope"}}]}
    service, dispatch, _, _ = make_service(FakeLLM(plan=plan))
    task = await run_task(service, dispatch, "read my note")
    assert task.status == "done"
    assert task.result.startswith("Echo: Do step 1: Read the note")


def test_a_time_without_an_offset_is_the_users_own() -> None:
    assert _parse_due_at("2026-12-25 18:30", "Asia/Kolkata").isoformat() == "2026-12-25T18:30:00+05:30"
    assert _parse_due_at("2026-12-25T13:00:00Z", "Asia/Kolkata").isoformat() == "2026-12-25T13:00:00+00:00"


# ---------- HTTP API (no database: tasks run in the API process) ----------


@pytest.fixture
def client():
    from jarvis_ai.api.main import app

    with TestClient(app) as test_client:
        yield test_client


def _wait_for(client: TestClient, task_id: str, statuses: set[str], headers: dict | None = None) -> dict:
    for _ in range(100):
        body = client.get(f"/api/v1/tasks/{task_id}", headers=headers).json()
        if body["status"] in statuses:
            return body
        time.sleep(0.02)
    raise AssertionError(f"task stayed {body['status']}")


def test_api_create_list_get_and_stream(client: TestClient) -> None:
    resp = client.post("/api/v1/tasks", json={"request": "calculate 6*7"})
    assert resp.status_code == 201
    task_id = resp.json()["id"]

    body = _wait_for(client, task_id, {"done"})
    assert body["result"] == "42"
    assert body["steps"][0]["model_tier"] == "none"
    assert body["pending_action"] is None

    assert task_id in [t["id"] for t in client.get("/api/v1/tasks").json()]
    assert task_id in [t["id"] for t in client.get("/api/v1/tasks?status=done").json()]
    assert client.get("/api/v1/tasks?status=bogus").status_code == 422
    assert body["pinned"] is False
    assert client.put(f"/api/v1/tasks/{task_id}/pin", json={"pinned": True}).json()["pinned"] is True
    assert client.put("/api/v1/tasks/does-not-exist/pin", json={"pinned": True}).status_code == 404

    with client.stream("GET", f"/api/v1/tasks/{task_id}/stream") as stream:
        events = [json.loads(line[6:]) for line in stream.iter_lines() if line.startswith("data: ")]
    assert events[0]["type"] == "task" and events[0]["task"]["status"] == "done"
    assert events[-1] == {"type": "end", "status": "done"}


def test_api_errors(client: TestClient) -> None:
    assert client.get("/api/v1/tasks/does-not-exist").status_code == 404
    assert client.post("/api/v1/tasks/does-not-exist/cancel").status_code == 404
    assert client.post("/api/v1/tasks", json={"request": ""}).status_code == 422
    assert client.post("/api/v1/tasks", json={"request": "   "}).status_code == 422

    task_id = client.post("/api/v1/tasks", json={"request": "calculate 1+1"}).json()["id"]
    _wait_for(client, task_id, {"done"})
    assert client.post(f"/api/v1/tasks/{task_id}/cancel").status_code == 409
    assert client.post(f"/api/v1/tasks/{task_id}/retry").status_code == 409


def test_api_approve_routes_task_actions_to_the_task(client: TestClient) -> None:
    """/actions/:id/approve runs a task's waiting step instead of the chat path."""
    from jarvis_ai.api.main import app
    from jarvis_ai.tasks.models import StepSpec

    service = app.state.tasks
    H = {"X-User-ID": "api-user"}  # approval-tier tools need a signed-in user

    async def waiting_task() -> str:
        # The stub planner never names tools, so build the step by hand and run it.
        task = await service.store.create("api-user", "Save", "save x")
        step = StepSpec(name="Save", model_tier="none", tool="save_note", arguments={"content": "x"})
        await service.store.add_steps(task.id, [step])
        await service._runner.run("api-user", task.id)
        return task.id

    task_id = client.portal.call(waiting_task)  # on the app's event loop
    body = client.get(f"/api/v1/tasks/{task_id}", headers=H).json()
    assert body["status"] == "waiting"
    action_id = body["pending_action"]["action_id"]

    resp = client.post(f"/api/v1/actions/{action_id}/approve", headers=H)
    assert resp.status_code == 200
    assert resp.json()["task_id"] == task_id
    assert _wait_for(client, task_id, {"done"}, H)["status"] == "done"
    assert client.post(f"/api/v1/actions/{action_id}/approve", headers=H).status_code == 409
