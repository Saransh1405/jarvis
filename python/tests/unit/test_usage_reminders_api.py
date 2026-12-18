from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from jarvis_ai.api.main import app


@pytest.fixture
def client() -> TestClient:
    with TestClient(app) as test_client:
        yield test_client


def test_usage_without_database_returns_empty_series(client: TestClient) -> None:
    resp = client.get("/api/v1/usage?days=7&tz=Asia/Kolkata")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["days"]) == 7
    assert all(d["calls"] == 0 for d in data["days"])
    assert data["today"]["date"] == data["days"][-1]["date"]
    assert data["by_step"] == []


def test_usage_bad_timezone_falls_back_to_utc(client: TestClient) -> None:
    resp = client.get("/api/v1/usage?days=3&tz=Not/AZone")
    assert resp.status_code == 200
    assert len(resp.json()["days"]) == 3


def test_usage_rejects_out_of_range_days(client: TestClient) -> None:
    assert client.get("/api/v1/usage?days=0").status_code == 422
    assert client.get("/api/v1/usage?days=91").status_code == 422


def test_reminders_list_returns_upcoming_only(client: TestClient) -> None:
    import asyncio

    store = app.state.reminders
    due = datetime.now(timezone.utc) + timedelta(hours=2)
    first = asyncio.run(store.create(user_id="", message="Call mum", due_at=due))
    second = asyncio.run(store.create(user_id="", message="Pay rent", due_at=due + timedelta(days=1)))
    asyncio.run(store.mark_done("", second))

    rows = client.get("/api/v1/reminders").json()
    messages = [r["message"] for r in rows]
    assert "Call mum" in messages
    assert "Pay rent" not in messages
    item = next(r for r in rows if r["id"] == first)
    assert item["recurring"] is False and item["done"] is False

    all_rows = client.get("/api/v1/reminders?include_done=true").json()
    assert "Pay rent" in [r["message"] for r in all_rows]
