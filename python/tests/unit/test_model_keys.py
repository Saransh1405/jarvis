"""Users' own model keys, run through the real vendor SDKs against a local fake provider."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from jarvis_ai.actions.memory import InMemoryPendingActionsStore
from jarvis_ai.api.main import app
from jarvis_ai.config.settings import Settings
from jarvis_ai.llm import patience
from jarvis_ai.llm.base import ModelKeyError
from jarvis_ai.llm.errors import BUSY
from jarvis_ai.llm.openai_provider import OpenAIProvider
from jarvis_ai.llm.stub import StubLLMProvider
from jarvis_ai.model_keys import build_model_keys, service
from jarvis_ai.model_keys.service import ModelKeys
from jarvis_ai.model_keys.store import InMemoryModelKeys
from jarvis_ai.observability.usage_meter import InMemoryUsageMeter
from jarvis_ai.orchestrator.orchestrator import Orchestrator
from jarvis_ai.tasks import InlineDispatcher, InMemoryTasksStore, TaskService, build_task_runner

GOOD = "sk-good-key-1234"
BAD = "sk-bad-key-9999"


class Provider(BaseHTTPRequestHandler):
    """Speaks just enough of the OpenAI and Anthropic APIs."""

    seen: list[tuple[str, str, dict]] = []
    failures = 0  # how many more times the model "busy" says 503

    def _reply(self, status: int, body: dict) -> None:
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("x-should-retry", "false")
        self.end_headers()
        self.wfile.write(raw)

    def _handle(self, body: dict) -> None:
        key = self.headers.get("x-api-key") or (self.headers.get("Authorization") or "").removeprefix("Bearer ")
        Provider.seen.append((self.path, key, body))
        if key != GOOD:
            return self._reply(401, {"error": {"message": f"Incorrect API key: {key}", "type": "auth"}})
        if self.path.startswith(("/models", "/v1/models")):
            names = ["chat-b", "chat-a", "text-embedding-9"]
            return self._reply(200, {"object": "list", "has_more": False, "data": [{"id": n} for n in names]})
        if body["model"] == "missing":
            return self._reply(404, {"error": {"message": "no such model"}})
        if body["model"] == "broke":
            return self._reply(429, {"error": {"message": "x", "code": "insufficient_quota"}})
        if body["model"] == "busy" and Provider.failures:
            Provider.failures -= 1
            return self._reply(503, {"error": {"message": "The model is overloaded.", "status": "UNAVAILABLE"}})
        if self.path == "/v1/messages":
            return self._reply(200, {
                "id": "m", "type": "message", "role": "assistant", "model": body["model"], "stop_reason": "end_turn",
                "content": [{"type": "text", "text": "claude says hi"}], "usage": {"input_tokens": 5, "output_tokens": 2},
            })
        self._reply(200, {
            "id": "c", "object": "chat.completion", "created": 1, "model": body["model"],
            "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "own model says hi"}}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7},
        })

    def do_GET(self) -> None:
        self._handle({})

    def do_POST(self) -> None:
        self._handle(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))

    def log_message(self, *args) -> None:
        pass


@pytest.fixture(autouse=True)
def provider(monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setattr(service, "PROVIDERS", dict.fromkeys(service.PROVIDERS, url))
    Provider.seen = []
    yield
    server.shutdown()
    server.server_close()


@pytest.fixture
def keys() -> ModelKeys:
    return ModelKeys(InMemoryModelKeys(), encryption_key=Fernet.generate_key().decode(), meter=InMemoryUsageMeter())


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["openai", "anthropic", "gemini", "openrouter"])
async def test_save_tests_the_key_then_encrypts_it(keys, name) -> None:
    assert await keys.models("u", name, GOOD) == ["chat-a", "chat-b"]
    await keys.save("u", name, "chat-a", f" {GOOD} ")
    assert await keys.list("u") == [{"provider": name, "model": "chat-a", "hint": "1234", "active": True}]
    assert GOOD not in repr(keys._store.rows)
    llm = await keys.for_user("u")
    assert (llm.name, llm.model) == (name, "chat-a")
    assert "hi" in await llm.complete("hello")
    assert [e.scope.step_type for e in keys._meter.events][0] == "key_check"
    assert await keys.for_user("someone-else") is None


@pytest.mark.asyncio
async def test_bad_keys_and_models_are_explained_and_not_saved(keys) -> None:
    for model, key, words in [
        ("chat-a", BAD, "refused your API key"),
        ("missing", GOOD, "doesn’t have a model called “missing”"),
        ("broke", GOOD, "out of credit"),
        ("chat-a", "has spaces in it", "doesn’t look like"),
        ("chat-a", None, "Enter an API key"),
    ]:
        with pytest.raises(ModelKeyError, match=words) as err:
            await keys.save("u", "openai", model, key)
        assert BAD not in str(err.value)
    assert await keys.list("u") == []


@pytest.mark.asyncio
async def test_change_model_switch_and_remove(keys) -> None:
    await keys.save("u", "openai", "chat-a", GOOD)
    await keys.save("u", "openai", "chat-b", None)  # keeps the saved key
    assert (await keys.for_user("u")).model == "chat-b"
    await keys.save("u", "anthropic", "claude-x", GOOD)
    assert [k["active"] for k in await keys.list("u")] == [True, False]
    await keys.use("u", "openai")
    assert (await keys.for_user("u")).name == "openai"
    await keys.use("u", None)
    assert await keys.for_user("u") is None
    with pytest.raises(ModelKeyError):
        await keys.use("u", "gemini")
    await keys.use("u", "openai")
    await keys.delete("u", "openai")
    assert await keys.for_user("u") is None


@pytest.mark.asyncio
async def test_chat_uses_the_users_model_and_others_keep_the_default(keys) -> None:
    await keys.save("u", "openai", "chat-a", GOOD)
    orch = Orchestrator(llm=StubLLMProvider(), model_keys=keys)
    mine = await orch.chat("hello", None, user_id="u")
    assert (mine["message"], mine["model"]) == ("own model says hi", "chat-a")
    assert (await orch.chat("hello", None, user_id="other"))["provider"] == "stub"
    events = [json.loads(e) async for e in orch.stream_chat("hello", None, user_id="u")]
    assert events[-1]["model"] == "chat-a"


async def _break_key(keys) -> None:
    """The saved key stops working, as if revoked at the provider."""
    await keys.save("u", "openai", "chat-a", GOOD)
    row = keys._store.rows[("u", "openai")]
    enc = keys._fernet.encrypt(BAD.encode()).decode()
    await keys._store.save_active(type(row)(**{**row.__dict__, "key_enc": enc}))


@pytest.mark.asyncio
async def test_revoked_key_is_reported_and_never_falls_back(keys) -> None:
    await _break_key(keys)
    orch = Orchestrator(llm=StubLLMProvider(), model_keys=keys)
    result = await orch.chat("hello", None, user_id="u")
    assert result["status_code"] == 400  # 401 would sign the user out of Jarvis
    assert "OpenAI refused your API key" in result["error"]


@pytest.mark.asyncio
async def test_server_key_problems_are_not_blamed_on_the_user() -> None:
    server = OpenAIProvider(BAD, "chat-a", base_url=service.PROVIDERS["openai"])
    result = await Orchestrator(llm=server).chat("hello", None, user_id="u")
    assert result["status_code"] == 502


@pytest.mark.asyncio
async def test_chat_tries_again_when_the_model_is_busy(monkeypatch) -> None:
    monkeypatch.setattr(patience, "CHAT_WAITS", (0.0, 0.0, 0.0))
    orch = Orchestrator(llm=OpenAIProvider(GOOD, "busy", base_url=service.PROVIDERS["openai"]))
    monkeypatch.setattr(Provider, "failures", 3)
    result = await orch.chat("hello", None, user_id="u")
    assert result["message"] == "own model says hi" and Provider.failures == 0

    monkeypatch.setattr(Provider, "failures", 9)
    result = await orch.chat("hello", None, user_id="u")
    assert result == {"error": BUSY, "status_code": 503} and Provider.failures == 5  # asked four times
    monkeypatch.setattr(Provider, "failures", 9)
    events = [json.loads(e) async for e in orch.stream_chat("hello", None, user_id="u")]
    assert events[-1] == {"type": "error", "error": BUSY, "status_code": 503}


@pytest.mark.asyncio
async def test_unreadable_key_blocks_approval_without_running_it(keys) -> None:
    pending = InMemoryPendingActionsStore()
    orch = Orchestrator(llm=StubLLMProvider(), model_keys=keys, pending_actions=pending)
    await keys.save("u", "openai", "chat-a", GOOD)
    keys._fernet = Fernet(Fernet.generate_key())
    keys._cache.clear()
    action = await pending.create("u", "c1", "save_note", {"content": "x"}, [])
    result = await orch.approve_action(action, "u")
    assert result["status_code"] == 400 and "Enter it again" in result["error"]
    assert (await pending.get_for_user(action, "u")).status == "pending"


@pytest.mark.asyncio
async def test_tasks_run_on_the_users_model(keys) -> None:
    store, pending = InMemoryTasksStore(), InMemoryPendingActionsStore()
    runner = build_task_runner(Settings(), StubLLMProvider(), tasks=store, pending_actions=pending, model_keys=keys)
    dispatch = InlineDispatcher(runner)
    tasks = TaskService(store, runner, pending, dispatch)
    await keys.save("u", "openai", "chat-a", GOOD)
    task = await tasks.create("u", "write a poem")
    await dispatch.drain()
    assert (await tasks.get("u", task.id)).result == "own model says hi"
    await _break_key(keys)
    task = await tasks.create("u", "write a poem")
    await dispatch.drain()
    assert "refused your API key" in (await tasks.get("u", task.id)).error


@pytest.mark.asyncio
async def test_gemini_fields_in_history_do_not_reach_openai(keys) -> None:
    llm = OpenAIProvider(GOOD, "chat-a", base_url=service.PROVIDERS["openai"])
    call = {"id": "c1", "type": "function", "function": {"name": "f", "arguments": "{}"}, "extra_content": {"google": {}}}
    history = [{"role": "assistant", "content": "", "tool_calls": [call]}, {"role": "tool", "tool_call_id": "c1", "content": "x"}]
    await llm.agent_turn(history, [])
    assert "extra_content" not in json.dumps(Provider.seen[-1][2])
    assert "extra_content" in call  # the caller's copy is untouched


def test_off_without_an_encryption_key() -> None:
    assert build_model_keys(Settings(token_encryption_key="")) is None
    assert build_model_keys(Settings(token_encryption_key="bad")) is None


def test_routes(keys) -> None:
    base, headers = "/api/v1/model-keys", {"X-User-ID": "u"}
    with TestClient(app) as client:
        app.state.model_keys = None
        assert client.get(base).status_code == 401
        assert client.get(base, headers=headers).json()["configured"] is False
        assert client.put(f"{base}/openai", json={"model": "m", "key": GOOD}, headers=headers).status_code == 503
        app.state.model_keys = keys
        found = client.post(f"{base}/models", json={"provider": "openai", "key": GOOD}, headers=headers)
        assert found.json() == {"models": ["chat-a", "chat-b"]}
        bad = client.put(f"{base}/openai", json={"model": "chat-a", "key": BAD}, headers=headers)
        assert bad.status_code == 400 and BAD not in bad.text
        assert client.put(f"{base}/evil", json={"model": "m", "key": GOOD}, headers=headers).status_code == 422
        saved = client.put(f"{base}/openai", json={"model": "chat-a", "key": GOOD}, headers=headers)
        assert saved.json()["keys"][0]["active"] is True and GOOD not in saved.text
        off = client.post(f"{base}/active", json={"provider": None}, headers=headers).json()
        assert off["keys"][0]["active"] is False
        assert client.delete(f"{base}/openai", headers=headers).json()["keys"] == []
