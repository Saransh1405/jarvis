"""HTTP API for the computer page: watch the browser, take control, and manage saved logins."""

import logging

from fastapi import APIRouter, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field

from jarvis_ai.actions.edit import editable
from jarvis_ai.apps.catalog import ask_words
from jarvis_ai.browser.providers import BrowserError
from jarvis_ai.browser.service import Browsers
from jarvis_ai.tasks.models import FINAL_STATUSES
from jarvis_ai.tasks.service import TaskConflict

logger = logging.getLogger(__name__)
router = APIRouter()


class ControlBody(BaseModel):
    held: bool


class OpenBody(BaseModel):
    url: str = Field(min_length=3, max_length=2000)


def _user(x_user_id: str | None) -> str:
    if not x_user_id:
        raise HTTPException(status_code=401, detail="user_id required")
    return x_user_id


def _browsers(request: Request) -> Browsers:
    browsers = getattr(request.app.state, "browsers", None)
    if browsers is None:
        raise HTTPException(status_code=503, detail="The browser isn’t set up on this server.")
    return browsers


async def _view(request: Request, user_id: str) -> dict:
    status = await _browsers(request).status(user_id)
    session = status["session"]
    task = None
    if session is not None and session["task_id"]:
        task = await request.app.state.tasks.get(user_id, session["task_id"])
    ask = task.waiting_step().ask if task is not None and task.status == "waiting" and task.waiting_step() else None
    return {
        "set_up": True,
        **status,
        "task": {"id": task.id, "title": task.title, "status": task.status, "bot_id": task.bot_id, "pending_action": ask and {**ask, "words": ask_words(ask["tool_name"]), "editable": editable(ask["tool_name"], ask["arguments"])}}
        if task is not None
        else None,
    }


@router.get("/api/v1/browser")
async def browser_status(
    request: Request, response: Response, x_user_id: str | None = Header(default=None, alias="X-User-ID")
):
    user_id = _user(x_user_id)
    response.headers["Cache-Control"] = "no-store"  # holds the live view's address
    if getattr(request.app.state, "browsers", None) is None:
        return {"set_up": False, "allowed": False, "used_minutes": 0, "limit_minutes": 0, "saved_logins": False,
                "log": [], "session": None, "task": None}
    try:
        return await _view(request, user_id)
    except BrowserError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None


@router.post("/api/v1/browser/control")
async def control_browser(
    body: ControlBody, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")
):
    """Take control, or hand it back. Handing back also answers a bot that is waiting for the user."""
    user_id, browsers = _user(x_user_id), _browsers(request)
    try:
        if body.held:
            await browsers.take(user_id)
        else:
            task_id = await browsers.give_back(user_id)
            if task_id is not None:
                await _carry_on(request, user_id, task_id)
        return await _view(request, user_id)
    except (BrowserError, TaskConflict) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


async def _carry_on(request: Request, user_id: str, task_id: str) -> None:
    tasks = request.app.state.tasks
    task = await tasks.get(user_id, task_id)
    if task is None or task.status in FINAL_STATUSES:
        await _browsers(request).close(task_id, force=True)
        return
    step = task.waiting_step() if task.status == "waiting" else None
    if step is not None and step.ask and step.ask["tool_name"] == "browser_hand_over":
        await tasks.approve_action(step.ask["action_id"], user_id)


@router.post("/api/v1/browser/open")
async def open_browser(body: OpenBody, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    """Open a site without a task, usually to log in once for the bots."""
    user_id = _user(x_user_id)
    try:
        await _browsers(request).open_own(user_id, body.url)
        return await _view(request, user_id)
    except BrowserError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


@router.delete("/api/v1/browser/logins", status_code=204)
async def clear_logins(request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    try:
        await _browsers(request).clear_logins(_user(x_user_id))
    except BrowserError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
