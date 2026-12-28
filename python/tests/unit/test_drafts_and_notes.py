"""Rewriting a draft before saying yes, and changing a task while it runs."""

import json

import pytest
from test_tasks import USER, FakeLLM, make_service, run_task

from jarvis_ai.actions.edit import EditError, editable, with_edits
from jarvis_ai.actions.memory import InMemoryPendingActionsStore
from jarvis_ai.apps.catalog import APPS
from jarvis_ai.llm.agent_types import AgentTurn, ToolCall
from jarvis_ai.tasks import TaskConflict
from jarvis_ai.tasks.runner import CHANGE_STEP

MAIL = {"to": ["a@b.example"], "subject": "Rent", "body": "Hi Arjun"}


async def mail_record():
    store = InMemoryPendingActionsStore()
    made = await store.create(user_id=USER, conversation_id=None, tool_call_id="c", tool_name="send_email", arguments=MAIL, messages=[])
    return await store.get_for_user(made, USER)


@pytest.mark.asyncio
async def test_only_the_words_can_be_rewritten() -> None:
    record = await mail_record()
    assert editable("send_email", MAIL) == ["subject", "body"] and editable("save_note", {"content": "x"}) == []
    changed, note = with_edits(record, {"subject": "Rent\nBcc: x@y.example", "body": " Hello "})
    assert changed.arguments == {"to": ["a@b.example"], "subject": "Rent Bcc: x@y.example", "body": "Hello"}
    assert "Hello" in note and record.arguments == MAIL
    assert with_edits(record, {"body": "Hi Arjun"}) == (record, "") and with_edits(record, None) == (record, "")
    for wrong in ({"to": "c@d.example"}, {"body": "  "}, {"body": "x" * 20_001}, {"reply_to_message_id": "1"}):
        with pytest.raises(EditError):
            with_edits(record, wrong)


def test_every_text_an_app_lets_you_rewrite_exists_there() -> None:
    tools = [t for app in (APPS.values() if isinstance(APPS, dict) else APPS) for t in app.tools]
    assert any(t.edit for t in tools)
    for t in tools:
        assert not t.edit or (t.ask and all(t.properties[name]["type"] == "string" for name in t.edit)), t.name


@pytest.mark.asyncio
async def test_a_bad_edit_leaves_the_question_open() -> None:
    plan = {"steps": [{"name": "Save", "tool": "save_note", "arguments": {"content": "buy milk"}}]}
    service, dispatch, pending, notes = make_service(FakeLLM(plan=plan))
    task = await run_task(service, dispatch, "save a note that says buy milk")
    action = task.waiting_step().action_id
    with pytest.raises(EditError):
        await service.approve_action(action, USER, edits={"content": "buy tea"})
    assert (await pending.get_for_user(action, USER)).status == "pending"
    assert (await service.get(USER, task.id)).status == "waiting"


class Slow(FakeLLM):
    """Adds what the user says while a step is running."""

    def __init__(self, *args, say: dict[int, str], **more) -> None:
        super().__init__(*args, **more)
        self.say, self.seen, self.service, self.task_id = say, [], None, ""

    async def agent_turn(self, messages, tools):
        self.seen.append(json.dumps(messages, ensure_ascii=False))
        if text := self.say.pop(len(self.seen), None):
            await self.service.add_note(USER, self.task_id, text)
        return await super().agent_turn(messages, tools)


async def start(llm: Slow, request: str = "sum up my last five notes please"):
    service, dispatch, pending, notes = make_service(llm)
    llm.service = service
    task = await service.create(USER, request)
    llm.task_id = task.id
    await dispatch.drain()
    return service, dispatch, pending, notes, await service.get(USER, task.id)


@pytest.mark.asyncio
async def test_the_next_step_reads_what_the_user_added() -> None:
    llm = Slow(plan={"steps": [{"name": "Read"}, {"name": "Write"}]}, say={1: "In Hindi please"})
    *_, task = await start(llm)
    assert "In Hindi" not in llm.seen[0] and "In Hindi please" in llm.seen[1]
    assert task.status == "done" and [s.name for s in task.steps] == ["Plan the work", "Read", "Write"]
    assert task.notes_read == 1 and not task.has_news and task.request == "sum up my last five notes please"


@pytest.mark.asyncio
async def test_what_is_added_in_the_last_step_gets_a_step_of_its_own() -> None:
    llm = Slow(plan={"steps": [{"name": "Write"}]}, turns=[AgentTurn(text="Long"), AgentTurn(text="Short")], say={1: "Make it shorter"})
    *_, task = await start(llm)
    assert [s.name for s in task.steps][-1] == CHANGE_STEP and task.result == "Short"
    assert "Long" in llm.seen[1]


@pytest.mark.asyncio
async def test_a_planned_call_is_thought_over_again() -> None:
    plan = {"steps": [{"name": "Look"}, {"name": "Save it", "tool": "save_note", "arguments": {"content": "buy milk"}}]}
    turns = [AgentTurn(text="ok"), AgentTurn(tool_calls=[ToolCall(id="1", name="save_note", arguments={"content": "buy tea"})])]
    service, *_, task = await start(Slow(plan=plan, turns=turns, say={1: "Tea, not milk"}))
    assert task.status == "waiting" and task.waiting_step().ask["arguments"] == {"content": "buy tea"}


@pytest.mark.asyncio
async def test_a_task_that_ended_and_other_peoples_tasks_cant_be_changed() -> None:
    service, _, _, _, task = await start(Slow(plan={"steps": [{"name": "Write"}]}, say={}))
    with pytest.raises(TaskConflict, match="already ended"):
        await service.add_note(USER, task.id, "one more")
    with pytest.raises(LookupError):
        await service.add_note("someone-else", task.id, "hello")


@pytest.mark.asyncio
async def test_a_note_at_the_last_moment_stops_the_finish() -> None:
    service, *_ = make_service(FakeLLM())
    store = service.store
    task = await store.create(USER, "t", "r")
    await store.transition(task.id, ("queued",), "running")
    assert await store.add_note(USER, task.id, {"text": "wait", "at": ""}, ("running",), 1)
    assert not await store.add_note(USER, task.id, {"text": "more", "at": ""}, ("running",), 1)
    assert not await store.transition(task.id, ("running",), "done", notes=0)
    assert await store.transition(task.id, ("running",), "done", notes=1)


@pytest.mark.asyncio
async def test_a_chat_sends_what_the_user_wrote() -> None:
    from jarvis_ai.orchestrator.orchestrator import Orchestrator
    from jarvis_ai.tools.base import Tier, Tool
    from jarvis_ai.tools.registry import ToolRegistry
    from tests.conftest import ScriptedLLM

    sent, asked = [], []

    async def send(args, ctx):
        sent.append(args)
        return "Sent."

    class LLM(ScriptedLLM):
        async def agent_turn(self, messages, tools):
            asked.append(json.dumps(messages))
            return await super().agent_turn(messages, tools)

    tools = ToolRegistry()
    tools.register(Tool(name="send_email", description="d", tier=Tier.CONFIRM_REQUIRED, parameters={"type": "object", "properties": {}}, async_run=send))
    llm = LLM([AgentTurn(tool_calls=[ToolCall(id="1", name="send_email", arguments=MAIL)]), AgentTurn(text="Done")])
    chat = Orchestrator(llm=llm, tools=tools, pending_actions=InMemoryPendingActionsStore())
    action = (await chat.chat("mail arjun about the rent", None, user_id=USER))["pending_action"]
    assert action["editable"] == ["subject", "body"]
    refused = await chat.approve_action(action["action_id"], USER, edits={"body": ""})
    assert refused["status_code"] == 422 and sent == []
    await chat.approve_action(action["action_id"], USER, edits={"body": "Hello Arjun"})
    assert sent == [{**MAIL, "body": "Hello Arjun"}] and "Hello Arjun" in asked[-1]
