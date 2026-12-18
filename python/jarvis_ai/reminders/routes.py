"""HTTP API for listing a user's upcoming reminders (read-only)."""

from fastapi import APIRouter, Header, HTTPException, Query, Request
from pydantic import BaseModel

router = APIRouter()


class ReminderItem(BaseModel):
    id: str
    message: str
    due_at: str
    timezone: str
    status: str
    recurring: bool
    done: bool


@router.get("/api/v1/reminders", response_model=list[ReminderItem])
async def list_reminders(
    request: Request,
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
    include_done: bool = Query(default=False),
) -> list[ReminderItem]:
    store = getattr(request.app.state, "reminders", None)
    if store is None:
        raise HTTPException(status_code=503, detail="reminders store is not configured")
    if getattr(request.app.state, "db_pool", None) is not None and not x_user_id:
        raise HTTPException(status_code=401, detail="user_id required")
    rows = await store.list_for_user(x_user_id or "", include_done=include_done)
    return [
        ReminderItem(
            id=r.id,
            message=r.message,
            due_at=r.due_at.isoformat(),
            timezone=r.timezone,
            status=r.status,
            recurring=bool(r.rrule),
            done=r.done,
        )
        for r in rows
    ]
