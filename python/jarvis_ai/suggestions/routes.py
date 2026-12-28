"""HTTP API for what Jarvis offers to do."""

from datetime import datetime

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel

from jarvis_ai.billing.plans import PlanLimitError
from jarvis_ai.bots import BotUnavailable
from jarvis_ai.suggestions.service import SkillError, SuggestionError, Suggestions

router = APIRouter()


class SuggestionOut(BaseModel):
    id: str
    bot_id: str | None
    topic: str  # email, calendar, tasks or routine
    title: str
    text: str
    request: str
    days: list[int] | None = None  # 0 = Monday, for a routine
    time: str | None = None
    created_at: datetime


class AcceptedOut(BaseModel):
    task_id: str | None = None
    skill_id: str | None = None


class DismissIn(BaseModel):
    less: bool = False  # and offer nothing about this topic for a month


def _user(x_user_id: str | None) -> str:
    if not x_user_id:
        raise HTTPException(status_code=401, detail="user_id required")
    return x_user_id


def _service(request: Request) -> Suggestions:
    return request.app.state.suggestions


@router.get("/api/v1/suggestions", response_model=list[SuggestionOut])
async def list_suggestions(request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    return [
        SuggestionOut(
            id=s.id, bot_id=s.bot_id, topic=s.topic, title=s.title, text=s.text, request=s.request, days=s.days, time=s.at_time,
            created_at=s.created_at,
        )
        for s in await _service(request).list(_user(x_user_id))
    ]


@router.post("/api/v1/suggestions/{suggestion_id}/accept", response_model=AcceptedOut)
async def accept(suggestion_id: str, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")):
    """Start the task, or add the routine."""
    try:
        kind, made = await _service(request).accept(_user(x_user_id), suggestion_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="suggestion not found") from None
    except PlanLimitError as exc:
        raise HTTPException(status_code=402, detail=str(exc)) from None
    except (SuggestionError, SkillError, BotUnavailable) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    return AcceptedOut(**{f"{kind}_id": made})


@router.post("/api/v1/suggestions/{suggestion_id}/dismiss", status_code=204)
async def dismiss(
    suggestion_id: str, request: Request, body: DismissIn | None = None, x_user_id: str | None = Header(default=None, alias="X-User-ID")
) -> None:
    try:
        await _service(request).dismiss(_user(x_user_id), suggestion_id, less=body is not None and body.less)
    except LookupError:
        raise HTTPException(status_code=404, detail="suggestion not found") from None
    except SuggestionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
