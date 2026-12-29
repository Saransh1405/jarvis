"""The in-memory and the Postgres versions of what check-ins and changed tasks are kept in behave the same."""

import asyncio
import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
import pytest_asyncio

from jarvis_ai.suggestions import InMemorySuggestions, SuggestionsRepository
from jarvis_ai.tasks.memory import InMemoryTasksStore
from jarvis_ai.tasks.models import StepSpec
from jarvis_ai.tasks.repository import TasksRepository

OFFER = {"topic": "routine", "key": "routine:1", "title": "Bills", "text": "Why", "request": "Sum up bills", "days": [0, 2], "at_time": "10:00"}


@pytest_asyncio.fixture(params=["memory", "postgres"])
async def stores(request):
    if request.param == "memory":
        yield InMemoryTasksStore(), InMemorySuggestions()
        return
    if not (url := os.environ.get("JARVIS_TEST_DATABASE_URL")):
        pytest.skip("needs JARVIS_TEST_DATABASE_URL")
    from jarvis_ai.db import create_pool, run_migrations

    pool = await create_pool(url)
    await run_migrations(pool)
    await run_migrations(pool)  # every start runs them again
    yield TasksRepository(pool), SuggestionsRepository(pool)
    await pool.close()


@pytest.mark.asyncio
async def test_notes(stores) -> None:
    tasks, _ = stores
    user = str(uuid4())
    task = await tasks.create(user, "Title", "Request")
    assert (task.notes, task.notes_read) == ([], 0)
    notes = [{"text": f"note “{n}”", "at": "2026-12-28T00:00:00+00:00"} for n in range(4)]
    kept = await asyncio.gather(*(tasks.add_note(user, task.id, n, ("queued",), 3) for n in notes))
    assert sorted(kept) == [False, True, True, True]
    assert not await tasks.add_note("other", task.id, notes[0], ("queued",), 9)
    assert not await tasks.add_note(user, task.id, notes[0], ("running",), 9)
    now = await tasks.get(user, task.id)
    assert len(now.notes) == 3 and now.notes[0] in notes and now.has_news
    await tasks.update(task.id, notes_read=3)
    assert not (await tasks.get(user, task.id)).has_news
    assert not await tasks.transition(task.id, ("queued",), "done", notes=2, result="x")
    assert await tasks.transition(task.id, ("queued",), "running")
    assert await tasks.transition(task.id, ("running",), "done", notes=3, result="x")
    done = await tasks.get(user, task.id)
    assert (done.status, done.result) == ("done", "x")


@pytest.mark.asyncio
async def test_pinned_results(stores) -> None:
    tasks, _ = stores
    user = str(uuid4())
    old, *newer = [await tasks.create(user, f"T{n}", "Request") for n in range(3)]
    assert not old.pinned and not await tasks.pin(user, old.id, True)  # it has written nothing yet
    await tasks.update(old.id, status="done", result="x")
    before = await tasks.get(user, old.id)
    assert not await tasks.pin("other", old.id, True) and not await tasks.pin(user, "nonsense", True)
    assert await tasks.pin(user, old.id, True)
    after = await tasks.get(user, old.id)
    assert after.pinned and after.updated_at == before.updated_at
    newest = [t.id for t in reversed(newer)]
    assert [t.id for t in await tasks.list_for_user(user, limit=2)] == newest
    assert [t.id for t in await tasks.list_for_user(user, limit=2, pinned_too=True)] == [*newest, old.id]
    assert [t.id for t in await tasks.list_for_user(user, "queued", 1, pinned_too=True)] == newest[:1]
    assert await tasks.pin(user, old.id, False)
    assert [t.id for t in await tasks.list_for_user(user, limit=2, pinned_too=True)] == newest


@pytest.mark.asyncio
async def test_a_step_loses_its_planned_call(stores) -> None:
    tasks, _ = stores
    user = str(uuid4())
    task = await tasks.create(user, "Title", "Request")
    await tasks.add_steps(task.id, [StepSpec(name="Save", model_tier="none", tool="save_note", arguments={"content": "x"})])
    [step] = (await tasks.get(user, task.id)).steps
    await tasks.update_step(step.id, model_tier="small", tool=None, arguments=None)
    [step] = (await tasks.get(user, task.id)).steps
    assert (step.model_tier, step.tool, step.arguments) == ("small", None, None)


@pytest.mark.asyncio
async def test_what_the_user_started_lately(stores) -> None:
    tasks, _ = stores
    user = str(uuid4())
    mine = await tasks.create(user, "Title", "Request")
    await tasks.create(user, "Title", "Request", source="routine")
    now = datetime.now(timezone.utc)
    assert [t.id for t in await tasks.list_since(user, now - timedelta(days=1))] == [mine.id]
    assert await tasks.list_since(user, now + timedelta(days=1)) == []


@pytest.mark.asyncio
async def test_suggestions(stores) -> None:
    tasks, offers = stores
    user = str(uuid4())
    made = await offers.add(user, **OFFER)
    assert (made.days, made.at_time, made.bot_id, made.status) == ([0, 2], "10:00", None, "open")
    assert await offers.add(user, **OFFER) is None and await offers.add(str(uuid4()), **OFFER) is not None
    plain = await offers.add(user, topic="email", key="email:1", title="t", text="x", request="r", about="a")
    assert plain.days is None and [s.id for s in await offers.recent(user)] == [plain.id, made.id]
    assert await offers.get("other", made.id) is None and await offers.get(user, "nonsense") is None
    assert sorted(await asyncio.gather(*(offers.move(made, "open", "accepted") for _ in range(3)))) == [False, False, True]
    assert (await offers.get(user, made.id)).decided_at is not None
    assert await offers.move(made, "accepted", "open") and (await offers.get(user, made.id)).decided_at is None
    if isinstance(offers, SuggestionsRepository):
        await tasks.create(user, "Title", "Request")
        since = datetime.now(timezone.utc) - timedelta(days=1)
        assert user in await offers.active_users(since)
