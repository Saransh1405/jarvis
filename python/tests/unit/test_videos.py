"""Making and changing videos: the provider, the place held in a chat, the worker, the strict limit, and the tool."""

import json
from base64 import b64encode
from decimal import Decimal

import httpx
import pytest

from jarvis_ai.billing import build_billing
from jarvis_ai.billing.plans import PLANS, BillingError
from jarvis_ai.channels.telegram_api import TelegramAdapter
from jarvis_ai.channels.base import UserChannel
from jarvis_ai.config.settings import Settings
from jarvis_ai.files import FileError, Files, InMemoryFiles
from jarvis_ai.files.storage import LocalStorage
from jarvis_ai.jobs.memory import InMemoryJobQueue
from jarvis_ai.jobs.worker import TaskLane
from jarvis_ai.observability.tool_log import redact
from jarvis_ai.observability.usage_meter import InMemoryUsageMeter
from jarvis_ai.tools.context import ToolContext
from jarvis_ai.tools.file_tools import VIDEOS_PROMPT, files_prompt
from jarvis_ai.tools.registry import build_default_registry
from jarvis_ai.videos import VIDEO_JOB_KIND, GeminiVideos, Videos, build_videos
from tests.unit.test_images import picture
from tests.unit.test_recordings import recording

CLIP = recording("mp4", 3, pictures=True)


class Google:
    """Answers as Google documents it: a link, a file that takes a moment, and then it is deleted."""

    def __init__(self) -> None:
        self.asked: list[dict] = []
        self.calls: list[str] = []
        self.answers: list[int | Exception] = []  # before a good one
        self.data: bytes | None = CLIP
        self.inline, self.moved, self.why = False, False, "no"
        self.states = ["PROCESSING", "ACTIVE"]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(f"{request.method} {request.url.path}")
        if request.url.host == "elsewhere.test":
            assert "x-goog-api-key" not in request.headers
            return httpx.Response(200, content=self.data)
        assert request.headers["x-goog-api-key"] == "k"
        if request.method == "DELETE":
            return httpx.Response(200, json={})
        if request.url.path == "/v1beta/files/abc-1":
            return httpx.Response(200, json={"state": self.states.pop(0) if len(self.states) > 1 else self.states[0]})
        if request.url.path == "/v1beta/files/abc-1:download":
            return httpx.Response(302, headers={"location": "https://elsewhere.test/v"}) if self.moved else httpx.Response(200, content=self.data)
        assert request.url.path == "/v1beta/interactions"
        self.asked.append(json.loads(request.content))
        if self.answers:
            answer = self.answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return httpx.Response(answer, json={"error": {"code": answer, "status": "X", "message": self.why}})
        where = {"data": b64encode(self.data or b"").decode()} if self.inline else {
            "uri": "https://generativelanguage.googleapis.com/v1beta/files/abc-1:download?alt=media"}
        content = [{"type": "video", "mime_type": "video/mp4", **where}] if self.data else [{"type": "text", "text": "No."}]
        return httpx.Response(200, json={
            "id": "v1_x", "status": "completed", "steps": [{"type": "thought"}, {"type": "model_output", "content": content}],
            "usage": {"total_input_tokens": 100, "total_output_tokens": 46336, "output_tokens_by_modality": [{"modality": "video", "tokens": 46336}]},
        })


class Notifier:
    def __init__(self) -> None:
        self.told: list = []

    async def notify(self, user_id, kind, message, **more):
        self.told.append((user_id, message.text, message.files))


class World:
    def __init__(self, tmp_path) -> None:
        self.google, self.meter, self.notifier, self.jobs = Google(), InMemoryUsageMeter(), Notifier(), InMemoryJobQueue()
        self.billing = build_billing(Settings(plan_limits_enabled=True))
        self.files = Files(InMemoryFiles(), LocalStorage(str(tmp_path), "http://here"), self.billing)
        provider = GeminiVideos("k", "gemini-omni-1.2-flash", transport=httpx.MockTransport(self.google), wait=0.01)
        self.files.videos = self.videos = Videos(provider, self.files, self.billing, self.meter, self.notifier)
        self.billing.videos_on = True
        self.plan = PLANS["max"]

        async def allowance(_):
            return self.plan, self.plan

        self.billing.allowance = allowance

    def ctx(self, **more) -> ToolContext:
        return ToolContext(**{"user_id": "u", "files": self.files, "conversation_id": "c", "jobs": self.jobs} | more)

    async def run(self, ctx=None, **args) -> str:
        tool = build_default_registry(files=True, videos=True).get("create_video")
        return await tool.async_run({"name": "Ad", "description": "A kettle boils"} | args, ctx or self.ctx())

    async def work(self) -> None:
        """What the worker does, without waiting between tries."""
        for _ in range(5):
            for job in self.jobs.jobs.values():
                job.run_at = job.run_at.replace(year=2020)
            lane = TaskLane(self.jobs, {VIDEO_JOB_KIND: self.videos.handle}, kinds=(VIDEO_JOB_KIND,), lease_seconds=60, slots=2)
            await lane.fill()
            await lane.drain()

    async def used(self) -> int:
        return (await self.billing.overview("u"))["videos"]["used"]


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


@pytest.mark.asyncio
async def test_in_a_chat(world) -> None:
    ctx = world.ctx()
    assert "being made now" in await world.run(ctx, shape="tall", seconds=5)
    [ref] = ctx.made
    assert ref["waiting"] is True and ref["name"] == "Ad.mp4" and world.google.asked == [] and await world.used() == 1
    with pytest.raises(FileError, match="isn’t ready"):
        await world.files.link("u", ref["id"])
    assert await world.files._store.list("u") == []

    await world.work()
    [asked] = world.google.asked
    assert asked["response_format"] == {"type": "video", "delivery": "uri", "aspect_ratio": "9:16", "resolution": "720p", "duration": "5s"}
    assert asked["input"] == [{"type": "text", "text": "A kettle boils"}]
    assert world.google.calls[-2:] == ["DELETE /v1beta/files/abc-1", "DELETE /v1beta/interactions/v1_x"]  # Google keeps nothing
    [row] = await world.files._store.list("u")
    assert (row.id, row.mime, row.size, row.source, row.conversation_id) == (ref["id"], "video/mp4", len(CLIP), "made", "c")
    assert (await world.files.read("u", row.id))[1] == CLIP and await world.files._store.used("u") == len(CLIP)
    assert world.notifier.told == [("u", "Your video “Ad.mp4” is ready.", [row.ref])] and "waiting" not in row.ref
    [event] = world.meter.events
    assert (event.operation, event.scope.user_id, event.cost_usd) == ("video", "u", Decimal("0.00015") + Decimal("0.556032"))
    assert await world.used() == 1


@pytest.mark.asyncio
async def test_in_a_task_it_waits(world) -> None:
    ctx = world.ctx(task_id="t")
    assert "Made “Ad.mp4”." in await world.run(ctx)
    assert "waiting" not in ctx.made[0] and world.jobs.jobs == {} and world.notifier.told == []
    assert (await world.files.for_tasks("u", ["t"]))["t"][0]["name"] == "Ad.mp4"
    assert world.google.asked[0]["response_format"]["duration"] == "8s"
    assert "version 2" in await world.run(ctx)


@pytest.mark.asyncio
@pytest.mark.parametrize("inline", [True, False])
async def test_other_ways_it_can_come(world, inline) -> None:
    world.google.inline, world.google.moved = inline, not inline
    assert "Made" in await world.run(world.ctx(task_id="t"))
    assert "DELETE /v1beta/interactions/v1_x" in world.google.calls


@pytest.mark.asyncio
async def test_from_pictures_and_a_change(world) -> None:
    await world.files.save("u", "kettle.png", picture(), "upload")
    ctx = world.ctx(task_id="t")
    assert "Made" in await world.run(ctx, start_from=["kettle.png"])
    assert [i["type"] for i in world.google.asked[0]["input"]] == ["image", "text"]
    assert "version 2" in await world.run(ctx, description="Make it night", start_from=["Ad.mp4"])
    asked = world.google.asked[1]
    assert [i["type"] for i in asked["input"]] == ["video", "text"] and asked["generation_config"]["video_config"] == {"task": "edit"}
    assert asked["response_format"] == {"type": "video", "delivery": "uri"}  # it keeps its own shape and length

    await world.files.keep_made("u", "long.mp4", "video/mp4", recording("mp4", 17, pictures=True, sound=False), {})
    await world.files.save("u", "list.csv", b"a,b\n1,2\n", "upload")
    for start_from, words in (
        (["long.mp4"], "up to 15 seconds"), (["list.csv"], "not an image or a video"), (["Ad.mp4", "kettle.png"], "one video"), (["gone.mp4"], "no file called"),
    ):
        assert words in await world.run(start_from=start_from)
    assert len(world.google.asked) == 2 and await world.used() == 2


@pytest.mark.asyncio
async def test_what_is_asked_wrongly_costs_nothing(world, monkeypatch) -> None:
    for args in ({"name": "/"}, {"description": " "}, {"seconds": 30}, {"seconds": "long"}, {"start_from": ["a"] * 6}):
        assert (await world.run(**args)).startswith("Error:")

    async def full(*_):
        return 24_999_000_000

    monkeypatch.setattr(world.files._store, "used", full)
    assert "of space" in await world.run()
    assert await world.used() == 0 and world.jobs.jobs == {}


@pytest.mark.asyncio
async def test_the_strict_limit(world) -> None:
    for _ in range(8):
        assert "being made" in await world.run()
    assert "all 8 videos for this month on the Max plan" in await world.run()
    assert len(world.jobs.jobs) == 8 and len(world.files._store.rows) == 8
    world.plan = PLANS["pro"]
    assert "comes with the Max plan" in await world.run()


@pytest.mark.asyncio
async def test_a_busy_service_is_asked_again(world) -> None:
    world.google.answers = [429, httpx.ConnectError("down")]
    await world.run()
    await world.work()
    assert len(world.google.asked) == 3 and world.notifier.told[0][1] == "Your video “Ad.mp4” is ready." and await world.used() == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(("answers", "times", "words"), [
    # After a slow answer it may have been paid for, so it isn't asked for twice.
    ([503] * 3, 3, "too busy"), ([400], 1, "didn’t make it"), ([httpx.ReadTimeout("slow")], 1, "didn’t make it"), ([], 1, "may not allow"),
])
async def test_one_that_was_not_made_is_free(world, answers, times, words) -> None:
    world.google.answers = list(answers)
    if not answers:
        world.google.data = None
    await world.run()
    await world.work()
    assert len(world.google.asked) == times and await world.used() == 0 and await world.files._store.used("u") == 0
    [(_, told, files)] = world.notifier.told
    assert words in told and "didn’t count" in told and files == []


@pytest.mark.asyncio
async def test_lost_after_it_was_made(world) -> None:
    world.google.states = ["FAILED"]
    assert "didn’t send the video" in await world.run(world.ctx(task_id="t"))
    assert len(world.google.asked) == 1 and len(world.meter.events) == 1 and await world.used() == 0
    assert "DELETE /v1beta/files/abc-1" in world.google.calls


@pytest.mark.asyncio
async def test_a_key_without_billing(world) -> None:
    world.google.answers, world.google.why = [429], "Quota exceeded, limit: 0, on the Free Tier."
    assert "don’t try again" in await world.run(world.ctx(task_id="t"))
    assert len(world.google.asked) == 1


@pytest.mark.asyncio
async def test_deleted_while_waiting(world) -> None:
    ctx = world.ctx()
    await world.run(ctx)
    await world.files.delete("u", ctx.made[0]["id"])
    await world.work()
    assert world.google.asked == [] and world.notifier.told == [] and await world.used() == 0


@pytest.mark.asyncio
async def test_telegram_sends_it_once_ready(world) -> None:
    class Client:
        sent: list = []

        async def call(self, method, payload, files=None):
            self.sent.append((method, list(files or {})))
            return {"message_id": 1}

    ctx, client = world.ctx(), Client()
    await world.run(ctx)
    adapter, chat = TelegramAdapter(client, world.files), UserChannel("1", "u", "telegram", "9", None, "active")
    await adapter.send_files(chat, ctx.made)
    assert client.sent == []
    await world.work()
    await adapter.send_files(chat, world.notifier.told[0][2])
    assert client.sent == [("sendVideo", ["video"])]


@pytest.mark.asyncio
async def test_the_max_plan_is_only_offered_with_videos() -> None:
    billing = build_billing(Settings(plan_limits_enabled=True))
    assert [p["id"] for p in (await billing.overview("u"))["plans"]] == ["free", "own_key", "pro"]
    billing.videos_on = True
    plans = {p["id"]: p for p in (await billing.overview("u"))["plans"]}
    assert (plans["max"]["price_inr"], plans["max"]["videos"], plans["pro"]["videos"]) == (1499, 8, 0)
    paid = {
        "razorpay_key_id": "k", "razorpay_key_secret": "s", "razorpay_webhook_secret": "w", "razorpay_plan_own_key": "a", "razorpay_plan_pro": "b",
    }
    billing = build_billing(Settings(plan_limits_enabled=True, **paid))
    billing.videos_on = True
    assert [p["id"] for p in (await billing.overview("u"))["plans"]] == ["free", "own_key", "pro"]  # payments still work without it
    with pytest.raises(BillingError, match="isn’t available"):
        await billing.checkout("u", "max")
    billing = build_billing(Settings(plan_limits_enabled=True, **paid, razorpay_plan_max="c"))
    billing.videos_on = True
    assert "max" in [p["id"] for p in (await billing.overview("u"))["plans"]]


def test_only_where_it_is_set_up(world) -> None:
    assert "create_video" not in build_default_registry(files=True, images=True).names()
    assert VIDEOS_PROMPT in files_prompt(world.files)
    files = Files(InMemoryFiles(), None, world.billing)
    assert VIDEOS_PROMPT not in files_prompt(files)
    on = {"video_provider": "gemini", "gemini_api_key": "k"}
    assert build_videos(Settings(**on | {"video_provider": ""}), world.billing, None, files) is None
    assert build_videos(Settings(**on | {"gemini_api_key": ""}), world.billing, None, files) is None
    assert build_videos(Settings(**on), world.billing) is None and files.videos is None
    assert build_videos(Settings(**on), world.billing, None, files) is files.videos


def test_the_log_keeps_no_description() -> None:
    assert "secret" not in json.dumps(redact("create_video", {"name": "x", "description": "my secret"}, "my secret"))
