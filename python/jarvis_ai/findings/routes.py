"""HTTP API for the Findings screen: a bot's reports and what it remembers from them."""

from datetime import datetime

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel

from jarvis_ai.bots.routes import scope_for

router = APIRouter()
SHOWN = 200


class FindingOut(BaseModel):
    id: str
    task_id: str
    text: str
    url: str
    created_at: datetime


class ReportOut(BaseModel):
    task_id: str
    title: str
    finished_at: datetime | None
    routine: bool


class FindingsOut(BaseModel):
    reports: list[ReportOut]
    findings: list[FindingOut]


def _user(x_user_id: str | None) -> str:
    if not x_user_id:
        raise HTTPException(status_code=401, detail="user_id required")
    return x_user_id


@router.get("/api/v1/findings", response_model=FindingsOut)
async def list_findings(
    request: Request, bot_id: str | None = None, x_user_id: str | None = Header(default=None, alias="X-User-ID")
):
    user_id = _user(x_user_id)
    scope = await scope_for(request, user_id, bot_id)
    reports = await request.app.state.tasks.store.reports(user_id, scope)
    findings = await request.app.state.findings.recent(user_id, scope, limit=SHOWN)
    return FindingsOut(
        reports=[
            ReportOut(task_id=t.id, title=t.title, finished_at=t.finished_at, routine=t.source in ("routine", "trigger")) for t in reports
        ],
        findings=[FindingOut(**{k: getattr(f, k) for k in FindingOut.model_fields}) for f in findings],
    )


@router.delete("/api/v1/findings/{finding_id}", status_code=204)
async def delete_finding(
    finding_id: str, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")
):
    await request.app.state.findings.delete(_user(x_user_id), finding_id)
