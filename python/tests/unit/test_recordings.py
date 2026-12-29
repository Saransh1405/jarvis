"""Recordings: what they really are, their words and stills, the monthly minutes, and how a model gets them."""

import asyncio
import json
import math
from array import array
from base64 import b64decode, b64encode
from datetime import datetime, timezone
from decimal import Decimal
from io import BytesIO

import av
import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from jarvis_ai.api.main import app, settings
from jarvis_ai.billing import build_billing
from jarvis_ai.billing.plans import PlanLimitError
from jarvis_ai.config.settings import Settings
from jarvis_ai.files import FileError, Files, InMemoryFiles, build_recordings, service
from jarvis_ai.files.look import kind_of, plain_mime
from jarvis_ai.files.storage import LocalStorage, StorageError
from jarvis_ai.files.transcribe import GeminiTranscriber, HearError, Line, as_parts
from jarvis_ai.llm.anthropic_provider import _content
from jarvis_ai.llm.files import files_open, with_files
from jarvis_ai.observability.usage_meter import InMemoryUsageMeter
from jarvis_ai.tools.context import ToolContext
from jarvis_ai.tools.file_tools import RECORDINGS_PROMPT, files_prompt
from jarvis_ai.tools.registry import build_default_registry

FORMATS = {"mp3": "libmp3lame", "ipod": "aac", "wav": "pcm_s16le", "ogg": "libopus", "flac": "flac", "webm": "libopus", "adts": "aac"}


def recording(kind="mp3", seconds=2.0, pictures=False, sound=True) -> bytes:
    """A tone, and for a video a red then a blue picture."""
    out = BytesIO()
    with av.open(out, "w", format=kind) as made:
        audio = video = None
        if sound:
            audio = made.add_stream("aac" if kind in ("mp4", "mov") else FORMATS[kind], rate=48000, layout="mono")
        if pictures:
            video = made.add_stream("libvpx" if kind == "webm" else "libx264", rate=5)
            video.cctx.width, video.cctx.height, video.cctx.pix_fmt = 320, 180, "yuv420p"
            for n in range(int(seconds * 5)):
                made.mux(video.encode(av.VideoFrame.from_image(Image.new("RGB", (320, 180), "red" if n < seconds * 2.5 else "blue"))))
            made.mux(video.encode(None))
        if sound:
            wave = array("h", (int(8000 * math.sin(n / 20)) for n in range(4800)))
            fit = av.AudioResampler(format=audio.cctx.format, layout="mono", rate=48000, frame_size=audio.cctx.frame_size or 0)
            for n in range(int(seconds * 10)):
                frame = av.AudioFrame(format="s16", layout="mono", samples=4800)
                frame.sample_rate, frame.pts = 48000, n * 4800
                frame.planes[0].update(wave.tobytes())
                for part in fit.resample(frame):
                    made.mux(audio.encode(part))
            for part in fit.resample(None):
                made.mux(audio.encode(part))
            made.mux(audio.encode(None))
    return out.getvalue()


def word(text, start, end, speaker="spk:0", **more) -> dict:
    return {"type": "word_info", "text": text, "speaker": speaker, "start_offset": f"{start}s", "end_offset": f"{end}s", **more}


class Google:
    """Answers as Google does, and keeps what it was asked."""

    def __init__(self) -> None:
        self.asked: list[dict] = []
        self.answers: list[int | Exception] = []  # before a good one
        self.text = "Hello there. Yes, hi."
        self.words = [
            word("Hello", 0.1, 0.4, start_index=0, end_index=5), word("there.", 0.4, 0.8, start_index=6, end_index=12),
            word("Yes,", 1, 1.2, "spk:1", start_index=13, end_index=17), word("hi.", 1.2, 1.5, "spk:1", start_index=18, end_index=21),
        ]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1beta/interactions" and request.headers["x-goog-api-key"] == "k"
        self.asked.append(json.loads(request.content))
        if self.answers:
            answer = self.answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return httpx.Response(answer, json={"error": {"code": answer, "status": "X", "message": "no"}})
        content = [{"type": "text", "text": self.text, "annotations": self.words}] if self.text else []
        return httpx.Response(200, json={
            "id": "1", "status": "completed", "steps": [{"type": "model_output", "content": content}],
            "usage": {"total_input_tokens": 1000, "total_output_tokens": 100},
        })


class World:
    def __init__(self, tmp_path) -> None:
        self.google, self.meter = Google(), InMemoryUsageMeter()
        self.billing = build_billing(Settings(plan_limits_enabled=True))
        self.files = Files(InMemoryFiles(), LocalStorage(str(tmp_path), "http://here"), self.billing)
        self.files.transcriber = GeminiTranscriber("k", "gemini-transcribe-1", transport=httpx.MockTransport(self.google), wait=0)
        self.files.meter = self.meter
        self.billing.recordings_on = True

    async def open(self, row, question="What was said?"):
        message = {"role": "user", "content": question, "files": [row.ref]}
        with files_open(await self.files.open_for("u", [message], pdfs=True)):
            return *with_files(message), _content(message)

    async def used(self) -> int:
        return (await self.billing.overview("u"))["recordings"]["used"]


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


@pytest.mark.asyncio
@pytest.mark.parametrize(("kind", "mime"), [
    ("mp3", "audio/mpeg"), ("ipod", "audio/mp4"), ("wav", "audio/wav"), ("ogg", "audio/ogg"), ("flac", "audio/flac"), ("webm", "audio/webm"), ("adts", "audio/aac"),
])
async def test_every_kind_of_sound(world, kind, mime) -> None:
    row = await world.files.save("u", "a", recording(kind), "upload")
    assert (row.mime, row.pages, row.status) == (mime, 1, "ready")
    [asked] = world.google.asked
    assert asked["store"] is False and asked["input"][0]["mime_type"] == "audio/mp3"
    assert asked["generation_config"]["transcription_config"]["mode"]["diarization_mode"] == "speaker"
    assert kind_of(b64decode(asked["input"][0]["data"])) == "audio/mpeg"
    _, words, *_ = await world.open(row)
    assert "[0:00] Speaker 1: Hello there.\n[0:01] Speaker 2: Yes, hi." in words and "Recording, 0:02 long." in words and "may be wrong" in words


@pytest.mark.asyncio
@pytest.mark.parametrize(("kind", "mime"), [("mp4", "video/mp4"), ("mov", "video/quicktime"), ("webm", "video/webm")])
async def test_every_kind_of_video(world, kind, mime) -> None:
    row = await world.files.save("u", "a", recording(kind, 4, pictures=True), "upload")
    assert (row.mime, row.pages) == (mime, 2)
    sent, words, parts = await world.open(row)
    assert [f.mime for f in sent] == ["image/jpeg"] and "stills from the video" in words and "Speaker 2: Yes, hi." in words
    assert [p["type"] for p in parts] == ["image", "text"]
    sheet = Image.open(BytesIO(sent[0].data)).convert("RGB")
    assert sheet.width == 640 and sheet.getpixel((160, 150))[0] > 200 and sheet.getpixel((480, 150))[2] > 200  # first red, then blue
    await world.files.delete("u", row.id)
    with pytest.raises(StorageError):
        await world.files.storage.read(f"{row.id}.stills")


@pytest.mark.asyncio
async def test_without_sound_or_words(world) -> None:
    silent = await world.files.save("u", "a.mp4", recording("mp4", pictures=True, sound=False), "upload")
    assert world.google.asked == [] and await world.used() == 0
    assert "It has no sound." in (await world.open(silent))[1]
    world.google.text = ""
    tone = await world.files.save("u", "a.mp3", recording(), "upload")
    assert "Nobody was heard speaking" in (await world.open(tone))[1]


def test_what_is_not_a_recording() -> None:
    assert kind_of(b"\x00\x00\x00\x18ftypheic" + b"\x00" * 20) is None  # an iPhone photo
    assert kind_of(b"\xff\xd8\xff\xe0") == "image/jpeg"
    assert kind_of(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "image/webp"
    assert plain_mime("audio/webm;codecs=opus") == "audio/webm" and plain_mime("audio/x-m4a") == "audio/mp4"


@pytest.mark.asyncio
async def test_damaged_and_wrong_ones(world) -> None:
    good = recording("mp4", pictures=True)
    for name, data in {"cut.mp4": good[:200], "bad.mp3": b"ID3" + b"\x00" * 500}.items():
        with pytest.raises(FileError, match="damaged"):
            await world.files.save("u", name, data, "upload")
    begun = await world.files.start("u", "a.mp3", "audio/mp3", 10)
    assert begun["upload"]["headers"]["Content-Type"] == "audio/mpeg"
    await world.files.storage.write(begun["id"], "a.mp3", "audio/mpeg", b"plain text")
    with pytest.raises(FileError, match="what its name says"):
        await world.files.finish("u", begun["id"])
    assert await world.files._store.used("u") == 0 and world.google.asked == []


@pytest.mark.asyncio
async def test_the_minutes(world, monkeypatch) -> None:
    async def longest(_):
        return 1 / 60

    data = recording(seconds=4)
    with monkeypatch.context() as short:
        short.setattr(world.billing, "longest_recording", longest)
        with pytest.raises(PlanLimitError, match="too long"):
            await world.files.save("u", "a.mp3", data, "upload")
    assert await world.used() == 0
    await world.billing.take_recording("u", 9)
    await world.files.save("u", "a.mp3", data, "upload")
    assert await world.used() == 10
    with pytest.raises(PlanLimitError, match="all 10 minutes of recordings"):
        await world.files.save("u", "a.mp3", data, "upload")
    assert len(world.google.asked) == 1
    [event] = world.meter.events
    assert (event.operation, event.scope.user_id, event.cost_usd) == ("recording", "u", Decimal("0.002"))


@pytest.mark.asyncio
async def test_when_it_can_not_be_heard(world) -> None:
    world.google.answers = [429, 503]  # then it works
    await world.files.save("u", "a.mp3", recording(), "upload")
    assert len(world.google.asked) == 3 and await world.used() == 1
    for answers, times in (([503] * 3, 3), ([400], 1), ([httpx.ReadTimeout("slow")], 1)):
        world.google.asked.clear()
        world.google.answers = list(answers)
        with pytest.raises(FileError, match="couldn’t listen"):
            await world.files.save("u", "b.mp3", recording(), "upload")
        assert len(world.google.asked) == times and await world.used() == 1
    assert len(await world.files._store.list("u")) == 1


@pytest.mark.asyncio
async def test_a_long_one_is_asked_for_again(world, monkeypatch) -> None:
    monkeypatch.setattr(service, "FINISH_SECONDS", 0.05)
    data, go = recording(), asyncio.Event()
    hear = world.files.transcriber.hear

    async def slow(*args, **more):
        await go.wait()
        return await hear(*args, **more)

    monkeypatch.setattr(world.files.transcriber, "hear", slow)

    async def upload() -> str:
        begun = await world.files.start("u", "a.mp3", "audio/mpeg", len(data))
        await world.files.storage.write(begun["id"], "a.mp3", "audio/mpeg", data)
        return begun["id"]

    async def until_done(file_id):
        for _ in range(200):
            if (row := await world.files.finish("u", file_id)).status == "ready":
                return row
        raise AssertionError

    first = await upload()
    assert (await world.files.finish("u", first)).status == "waiting"
    with pytest.raises(LookupError):
        await world.files.finish("someone else", first)
    go.set()
    assert (await until_done(first)).status == "ready" and len(world.google.asked) == 1

    async def broken(*_, **__):
        await asyncio.sleep(0.01)
        raise HearError("no")

    monkeypatch.setattr(world.files.transcriber, "hear", broken)
    second = await upload()
    with pytest.raises(FileError, match="couldn’t listen"):  # also when it failed between two requests
        await until_done(second)
    with pytest.raises(LookupError):
        await world.files.finish("u", second)


@pytest.mark.asyncio
async def test_pieces_and_a_search(world) -> None:
    lines = await world.files._write_down([(b"a", 0.0), (b"b", 890.0)])
    assert [(round(line.at), line.speaker) for line in lines] == [(0, ""), (1, ""), (890, ""), (891, "")]  # who is who can't be matched between them
    assert "diarization_mode" not in world.google.asked[0]["generation_config"]["transcription_config"]["mode"]

    parts = as_parts([Line(n * 20, "", f"Point {n}. " + ("The budget is 40 lakh." if n == 190 else "word " * 80)) for n in range(200)])
    assert len(parts) == 67 and parts[-1].words.startswith("[1:06:00] Point 198.")
    row = await world.files.save("u", "Meeting.mp3", recording(), "upload")
    world.files._store._parts[row.id] = [world.files._store._parts[row.id][0], *parts]
    _, words, *_ = await world.open(row, "What is the budget?")
    assert "40 lakh" in words and "you only see the start" in words and len(words) < 62_000
    tool = build_default_registry(files=True).get("search_file")
    found = await tool.async_run({"name": "meeting", "words": "budget lakh"}, ToolContext(user_id="u", files=world.files))
    assert "[1:03:20] Point 190. The budget is 40 lakh." in found


def test_languages_without_spaces() -> None:
    from jarvis_ai.files.transcribe import _lines

    said = "こんにちは。元気です。"
    [line] = _lines({"text": said, "annotations": [word("こんにちは。", 0, 1, start_index=0, end_index=18), word("元気です。", 1, 2, start_index=18, end_index=33)]})
    assert line.words == said
    assert _lines({"text": "Only words."}) == [Line(0, "", "Only words.")] and _lines({"text": " "}) == []
    long = [word(f"w{n}." if n % 10 == 9 else f"w{n}", n, n + 1) for n in range(60)]
    assert [line.at for line in _lines({"text": "x", "annotations": long})] == [0, 20, 40]


@pytest.mark.asyncio
async def test_off_until_set_up(world, tmp_path) -> None:
    files = Files(InMemoryFiles(), LocalStorage(str(tmp_path), "http://here"), build_billing(Settings(plan_limits_enabled=True)))
    with pytest.raises(FileError, match="can’t read that kind of file yet"):
        await files.save("u", "a.mp3", recording(), "upload")
    assert (await files.overview("u"))["recordings"] is False and RECORDINGS_PROMPT not in files_prompt(files)
    build_recordings(Settings(recording_provider="gemini", gemini_api_key=""), files._billing, None, files)
    build_recordings(Settings(gemini_api_key="k"), files._billing, None, files)
    build_recordings(Settings(recording_provider="gemini", gemini_api_key="k"), files._billing)
    assert files.transcriber is None and (await files._billing.overview("u"))["recordings"] is None
    build_recordings(Settings(recording_provider="gemini", gemini_api_key="k"), files._billing, None, files)
    assert files.transcriber is not None and RECORDINGS_PROMPT in files_prompt(files)
    assert (await files._billing.overview("u"))["recordings"] == {"used": 0, "limit": 10}


def test_over_http(monkeypatch, tmp_path) -> None:
    for name, value in {
        "file_storage": "local", "files_local_dir": str(tmp_path), "files_local_url": "http://testserver", "recording_provider": "gemini", "gemini_api_key": "k",
    }.items():
        monkeypatch.setattr(settings, name, value)
    me, data = {"X-User-ID": "u"}, recording("webm")
    with TestClient(app) as c:
        app.state.files.transcriber = GeminiTranscriber("k", "m", transport=httpx.MockTransport(Google()), wait=0)
        assert c.get("/api/v1/files", headers=me).json()["recordings"] is True
        begun = c.post("/api/v1/files", json={"name": "a.webm", "mime": "audio/webm;codecs=opus", "size": len(data)}, headers=me).json()
        assert c.put(begun["upload"]["url"], content=data, headers=begun["upload"]["headers"]).status_code == 200
        assert c.get(f"/api/v1/files/{begun['id']}/link", headers=me).status_code == 409
        done = c.post(f"/api/v1/files/{begun['id']}/done", headers=me).json()
        assert (done["ready"], done["mime"]) == (True, "audio/webm")
        assert c.get(f"/api/v1/files/{begun['id']}/link", headers=me).status_code == 200
        said = c.post("/api/v1/files/spoken", json={"sound": b64encode(data).decode()}, headers=me)
        assert said.json() == {"text": "Hello there. Yes, hi."} and len(c.get("/api/v1/files", headers=me).json()["files"]) == 1
        assert c.post("/api/v1/files/spoken", json={"sound": "not base64!"}, headers=me).status_code == 422


@pytest.mark.asyncio
async def test_spoken_into_the_message_box(world, monkeypatch) -> None:
    async def nowhere(*_):
        raise AssertionError("it was stored")

    monkeypatch.setattr(world.files.storage, "write", nowhere)
    assert await world.files.spoken("u", recording("webm")) == "Hello there. Yes, hi."
    assert await world.used() == 1 and await world.files._store.list("u") == []
    with pytest.raises(FileError, match="isn’t what its name says"):
        await world.files.spoken("u", b"plain text")

    async def slow(*_, **__):
        await asyncio.sleep(60)

    monkeypatch.setattr(world.files.transcriber, "hear", slow)
    with pytest.raises(FileError, match="couldn’t listen"):
        await world.files.spoken("u", recording("webm"), 2)
    assert await world.used() == 1  # one that failed doesn't count
    await world.billing.take_recording("u", 9)
    with pytest.raises(PlanLimitError, match="all 10 minutes of recordings"):
        await world.files.spoken("u", recording("webm"))
    world.files.transcriber = None
    with pytest.raises(FileError, match="isn’t set up"):
        await world.files.spoken("u", recording("webm"))


@pytest.mark.asyncio
async def test_telegram(world) -> None:
    from tests.unit.test_phase1_channels import FakeOrchestrator, _service

    class Orch(FakeOrchestrator):
        async def chat(self, message, conversation_id=None, user_id=None, channel=None, file_ids=None):
            self.chats.append((message, len(file_ids or [])))
            return self.reply

    orch = Orch()
    svc, telegram, channels = _service(orch)
    svc._files = world.files

    async def download(file_id, most):
        return recording("ogg" if file_id == "v" else "mp4", pictures=file_id != "v")

    telegram.download = download
    await channels.link("user-1", "telegram", "9", "sam", datetime.now(timezone.utc))
    messages = [
        {"voice": {"file_id": "v"}}, {"voice": {"file_id": "v"}, "forward_origin": {}}, {"video_note": {"file_id": "n"}},
        {"video": {"file_id": "n", "file_name": "Trip.mp4"}, "caption": "Where is this?"},
    ]
    for n, message in enumerate(messages, 1):
        await svc.handle_update({"update_id": n, "message": {"chat": {"id": 9}, **message}})
    assert orch.chats == [
        ("Hello there. Yes, hi.", 0), ("I’ve attached Voice message.ogg.", 1), ("I’ve attached Video message.mp4.", 1), ("Where is this?", 1),
    ]
    assert len(await world.files._store.list("user-1")) == 3  # their own voice message isn't kept
    world.google.text = ""
    await svc.handle_update({"update_id": 9, "message": {"chat": {"id": 9}, "voice": {"file_id": "v"}}})
    assert "couldn’t hear anything" in telegram.sent[-1].text and len(orch.chats) == 4
