"""HTTP API for live reports."""

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from jarvis_ai.billing.plans import PlanLimitError
from jarvis_ai.bots import BotUnavailable
from jarvis_ai.reports.service import ReportConflict, Reports
from jarvis_ai.reports.store import Report
from jarvis_ai.skills.service import SkillError
from jarvis_ai.tasks.routes import TaskOut, task_out

router = APIRouter()


class ReportHead(BaseModel):
    id: str
    name: str
    bot_id: str | None
    how: str
    skill_id: str | None  # the skill or routine that wrote it last
    shared: bool
    updated_at: datetime


class CommentOut(BaseModel):
    id: int
    text: str
    about: str
    done: bool
    created_at: datetime


class ReportOut(ReportHead):
    share_key: str | None
    blocks: list[dict[str, Any]]  # see blocks.py; a button also has the name of its skill
    comments: list[CommentOut]


class SharedOut(BaseModel):
    """All that someone with the link gets."""

    name: str
    updated_at: datetime
    blocks: list[dict[str, Any]]


class Share(BaseModel):
    on: bool


class Press(BaseModel):
    skill_id: str = Field(min_length=1, max_length=100)


class CommentIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    text: str = Field(min_length=1, max_length=1000)
    about: str = Field(default="", max_length=120)


class Key(BaseModel):
    key: str = Field(max_length=100)


def _user(x_user_id: str | None) -> str:
    if not x_user_id:
        raise HTTPException(status_code=401, detail="user_id required")
    return x_user_id


def _reports(request: Request) -> Reports:
    return request.app.state.reports


async def _run(call):
    try:
        return await call
    except LookupError:
        raise HTTPException(status_code=404, detail="That report isn’t here any more.") from None
    except PlanLimitError as exc:
        raise HTTPException(status_code=402, detail=str(exc)) from None
    except (ReportConflict, SkillError, BotUnavailable) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


def _head(r: Report) -> dict[str, Any]:
    return {"id": r.id, "name": r.name, "bot_id": r.bot_id, "how": r.how, "skill_id": r.skill_id, "shared": r.share_key is not None, "updated_at": r.updated_at}


async def _whole(reports: Reports, r: Report) -> ReportOut:
    comments = [CommentOut(**vars(c)) for c in await reports.comments(r)]
    return ReportOut(**_head(r), share_key=r.share_key, blocks=await reports.with_names(r), comments=comments)


@router.get("/api/v1/reports", response_model=list[ReportHead])
async def list_reports(request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    return [_head(r) for r in await _reports(request).list(_user(x_user_id))]


@router.get("/api/v1/reports/{report_id}", response_model=ReportOut)
async def get_report(report_id: str, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    reports = _reports(request)
    return await _whole(reports, await _run(reports.get(_user(x_user_id), report_id)))


@router.delete("/api/v1/reports/{report_id}", status_code=204)
async def delete_report(report_id: str, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")) -> None:
    await _run(_reports(request).delete(_user(x_user_id), report_id))


@router.put("/api/v1/reports/{report_id}/share")
async def share_report(report_id: str, body: Share, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")) -> dict:
    return {"share_key": await _run(_reports(request).share(_user(x_user_id), report_id, body.on))}


@router.post("/api/v1/reports/{report_id}/refresh", response_model=TaskOut, status_code=201)
async def refresh_report(report_id: str, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    return task_out(await _run(_reports(request).refresh(_user(x_user_id), report_id)))


@router.post("/api/v1/reports/{report_id}/press", response_model=TaskOut, status_code=201)
async def press_button(report_id: str, body: Press, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    return task_out(await _run(_reports(request).press(_user(x_user_id), report_id, body.skill_id)))


@router.post("/api/v1/reports/{report_id}/comments", response_model=CommentOut, status_code=201)
async def add_comment(report_id: str, body: CommentIn, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    return vars(await _run(_reports(request).comment(_user(x_user_id), report_id, body.text, body.about)))


@router.delete("/api/v1/reports/{report_id}/comments/{comment_id}", status_code=204)
async def delete_comment(report_id: str, comment_id: int, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")) -> None:
    await _run(_reports(request).uncomment(_user(x_user_id), report_id, comment_id))


@router.post("/api/v1/shared-report", response_model=SharedOut)
async def open_shared(body: Key, request: Request):
    """Public. The key comes in the body, not in the address, so no log on the way has it."""
    report = await _reports(request).shared(body.key)
    if report is None:
        raise HTTPException(status_code=404, detail="This link doesn’t open anything. The person who shared it may have switched it off.")
    return SharedOut(name=report.name, updated_at=report.updated_at, blocks=[b for b in report.blocks if b["type"] != "button"])
