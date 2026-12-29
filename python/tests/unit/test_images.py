"""Making and changing pictures: the provider, the monthly limit, versions, and the tool."""

import json
from base64 import b64encode
from decimal import Decimal
from io import BytesIO

import httpx
import pytest
from PIL import Image

from jarvis_ai.billing import build_billing
from jarvis_ai.billing.plans import PlanLimitError
from jarvis_ai.config.settings import Settings
from jarvis_ai.files import Files, InMemoryFiles
from jarvis_ai.files.storage import LocalStorage
from jarvis_ai.images import GeminiImages, Images, build_images
from jarvis_ai.observability.tool_log import redact
from jarvis_ai.observability.usage_meter import InMemoryUsageMeter
from jarvis_ai.tools.context import ToolContext
from jarvis_ai.tools.file_tools import IMAGES_PROMPT, files_prompt
from jarvis_ai.tools.registry import build_default_registry


def picture(size=(40, 40), kind="PNG") -> bytes:
    out = BytesIO()
    Image.new("RGB", size, "red").save(out, kind)
    return out.getvalue()


class Google:
    """Answers as Google documents it, and keeps what it was asked."""

    def __init__(self) -> None:
        self.asked: list[dict] = []
        self.data: bytes | None = picture()
        self.status, self.why = 200, "no"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1beta/interactions" and request.headers["x-goog-api-key"] == "k"
        self.asked.append(json.loads(request.content))
        if self.status != 200:
            return httpx.Response(self.status, json={"error": {"code": self.status, "status": "X", "message": self.why}})
        content = [{"type": "image", "mime_type": "image/png", "data": b64encode(self.data).decode()}] if self.data else [{"type": "text", "text": "No."}]
        return httpx.Response(200, json={
            "id": "1", "status": "completed", "steps": [{"type": "thought"}, {"type": "model_output", "content": content}],
            "usage": {"total_input_tokens": 100, "total_output_tokens": 1120, "total_thought_tokens": 80, "output_tokens_by_modality": [{"modality": "image", "tokens": 1120}]},
        })


class World:
    def __init__(self, tmp_path) -> None:
        self.google, self.meter = Google(), InMemoryUsageMeter()
        self.billing = build_billing(Settings(plan_limits_enabled=True))
        self.files = Files(InMemoryFiles(), LocalStorage(str(tmp_path), "http://here"), self.billing)
        provider = GeminiImages("k", "gemini-nano-banana-3", transport=httpx.MockTransport(self.google))
        self.files.images = Images(provider, self.files, self.billing, self.meter)
        self.billing.images_on = True

    async def run(self, user="u", ctx=None, **args) -> str:
        tool = build_default_registry(files=True, images=True).get("create_image")
        return await tool.async_run({"name": "Poster", "description": "A red poster"} | args, ctx or ToolContext(user_id=user, files=self.files, conversation_id="c"))

    async def used(self, user="u"):
        return (await self.billing.overview(user))["images"]


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


@pytest.mark.asyncio
async def test_a_new_one_and_a_change(world) -> None:
    ctx = ToolContext(user_id="u", files=world.files, conversation_id="c")
    assert "Made “Poster.png”." in await world.run(ctx=ctx, shape="portrait")
    asked = world.google.asked[0]
    assert asked["response_format"] == {"type": "image", "mime_type": "image/png", "aspect_ratio": "3:4", "image_size": "1K"} and asked["store"] is False
    assert asked["input"] == [{"type": "text", "text": "A red poster"}]

    world.google.data = picture((90, 160))
    assert "version 2" in await world.run(ctx=ctx, name="Poster.png", description="Make it blue", start_from=["Poster.png"])
    assert world.google.asked[1]["input"][1]["type"] == "image" and world.google.asked[1]["response_format"]["aspect_ratio"] == "1:1"
    world.billing._store.usage.clear()  # Free has two a month
    await world.run(ctx=ctx, start_from=["Poster.png"])
    assert world.google.asked[2]["response_format"]["aspect_ratio"] == "9:16"  # from the newest one, in its own shape

    [ref] = ctx.made
    row = await world.files.get("u", ref["id"])
    assert (row.version, row.source, row.mime, row.conversation_id) == (3, "made", "image/png", "c")
    assert len(await world.files._store.list("u")) == 3  # the earlier ones stay
    assert (await world.files.content("u", row.id))["made_from"] == ["Poster.png"]


@pytest.mark.asyncio
async def test_a_photo_the_user_attached(world) -> None:
    await world.files.save("u", "me.jpg", picture((300, 200), "JPEG"), "upload")
    assert "Made “Card.png”" in await world.run(name="Card", start_from=["me.jpg"])
    sent = world.google.asked[0]["input"][1]
    assert sent["mime_type"] == "image/jpeg" and world.google.asked[0]["response_format"]["aspect_ratio"] == "3:2"
    assert "no file called" in await world.run(user="someone else", start_from=["me.jpg"])
    await world.files.save("u", "list.csv", b"a,b\n1,2\n", "upload")
    assert "not an image" in await world.run(start_from=["list.csv"])
    assert len(world.google.asked) == 1


@pytest.mark.asyncio
async def test_the_monthly_limit(world) -> None:
    assert await world.used() == {"used": 0, "limit": 2}
    for _ in range(2):
        assert (await world.run()).startswith("Made")
    refused = await world.run()
    assert "all 2 images for this month on the Free plan" in refused and len(world.google.asked) == 2
    assert await world.used() == {"used": 2, "limit": 2}
    assert (await world.run(user="v")).startswith("Made")


@pytest.mark.asyncio
@pytest.mark.parametrize(("status", "words"), [(200, "didn’t count"), (429, "busy"), (503, "busy"), (400, "don’t try again"), (403, "don’t try again")])
async def test_one_that_was_not_made_is_free(world, status, words) -> None:
    world.google.status, world.google.data = status, None
    result = await world.run()
    assert result.startswith("Error:") and words in result
    assert (await world.used())["used"] == 0 and await world.files._store.list("u") == []


@pytest.mark.asyncio
async def test_a_key_without_billing(world) -> None:
    world.google.status, world.google.why = 429, "Rate limit exceeded for model x (limit: 0 input tokens per minute on Free Tier)."
    assert "don’t try again" in await world.run()


@pytest.mark.asyncio
async def test_what_can_not_be_kept_is_not_made(world, monkeypatch) -> None:
    async def full(*_):
        return 199_000_000

    monkeypatch.setattr(world.files._store, "used", full)
    assert "of space" in await world.run()
    assert world.google.asked == [] and (await world.used())["used"] == 0
    for args in ({"name": "/"}, {"description": " "}, {"start_from": ["a"] * 6}):
        assert (await world.run(**args)).startswith("Error:")


@pytest.mark.asyncio
async def test_what_it_cost_is_noted(world) -> None:
    await world.run()
    [event] = world.meter.events
    assert (event.scope.user_id, event.scope.step_type, event.usage.output_tokens, event.usage.image_tokens) == ("u", "image", 1200, 1120)
    assert event.cost_usd == Decimal("0.00015") + Decimal("0.0006") + Decimal("0.0336")


@pytest.mark.asyncio
async def test_limits_can_be_off(tmp_path) -> None:
    billing = build_billing(Settings(plan_limits_enabled=False))
    assert await billing.take_image("u") is None
    billing = build_billing(Settings(plan_limits_enabled=True))
    seen = await billing.overview("u")
    assert seen["images"] is None and {p["images"] for p in seen["plans"]} == {0}  # not set up, so not promised
    with pytest.raises(PlanLimitError):
        for _ in range(3):
            await billing.take_image("u")


def test_only_where_it_is_set_up(world) -> None:
    assert "create_image" not in build_default_registry(files=True).names()
    assert IMAGES_PROMPT in files_prompt(world.files)
    files = Files(InMemoryFiles(), None, world.billing)
    assert IMAGES_PROMPT not in files_prompt(files)
    on = {"image_provider": "gemini", "gemini_api_key": "k"}
    assert build_images(Settings(**on | {"image_provider": ""}), world.billing, None, files) is None
    assert build_images(Settings(**on | {"gemini_api_key": ""}), world.billing, None, files) is None
    assert build_images(Settings(**on), world.billing) is None and files.images is None
    assert build_images(Settings(**on), world.billing, None, files) is files.images


def test_the_log_keeps_no_description() -> None:
    assert "secret" not in json.dumps(redact("create_image", {"name": "x", "description": "my secret"}, "my secret"))
