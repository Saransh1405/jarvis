"""HTTP API for viewing, editing, and deleting memories."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from jarvis_ai.bots.routes import scope_for
from jarvis_ai.builder.routes import one_message
from jarvis_ai.llm.usage import usage_scope
from jarvis_ai.memory import bring

router = APIRouter()


class MemoryItem(BaseModel):
    id: str
    kind: str
    content: str
    source: str
    importance: int
    confidence: float
    created_at: str
    updated_at: str | None = None
    bot_id: str | None = None


class MemoryPatch(BaseModel):
    content: str = Field(..., min_length=1, max_length=500)


def _iso(value) -> str | None:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _item(fact) -> MemoryItem:
    return MemoryItem(
        id=fact.id,
        kind=fact.kind,
        content=fact.content,
        source=fact.source,
        importance=fact.importance,
        confidence=fact.confidence,
        created_at=_iso(fact.created_at) or "",
        updated_at=_iso(fact.updated_at),
        bot_id=getattr(fact, "bot_id", None),
    )


def _store(request: Request):
    memory = getattr(request.app.state, "memory", None)
    if memory is None:
        raise HTTPException(status_code=503, detail="memory store is not configured")
    return memory


def _user_id(request: Request, x_user_id: str | None) -> str:
    pool = getattr(request.app.state, "db_pool", None)
    if pool is None:
        return x_user_id or ""
    if not x_user_id:
        raise HTTPException(status_code=401, detail="user_id required")
    return x_user_id


@router.get("/api/v1/memories", response_model=list[MemoryItem])
async def list_memories(
    request: Request,
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
    kind: str | None = Query(default=None),
    q: str | None = Query(default=None),
    bot_id: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> list[MemoryItem]:
    user_id = _user_id(request, x_user_id)
    if not user_id:
        return []
    store = _store(request)
    scope = await scope_for(request, user_id, bot_id)
    if scope:
        store = store.for_bot(scope)
    rows = await store.list(user_id, kind=kind, query=q, limit=limit, offset=offset)
    return [_item(row) for row in rows]


@router.get("/api/v1/memories/export")
async def export_memories(
    request: Request,
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
) -> dict:
    user_id = _user_id(request, x_user_id)
    if not user_id:
        return {"memories": []}
    rows = await _store(request).list(user_id, limit=500, offset=0, every_bot=True)
    return {"memories": [_item(row).model_dump() for row in rows]}


class Pasted(BaseModel):
    text: str = Field(max_length=bring.MAX_PASTE)


class FoundFact(BaseModel):
    content: str
    kind: str
    private: bool
    known: bool
    like_id: str
    like: str


class FoundOut(BaseModel):
    facts: list[FoundFact]
    left_out: int  # passwords, keys and ID numbers


class KeptFact(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    content: str = Field(min_length=1, max_length=500)
    kind: Literal["fact", "preference", "person", "goal", "episode"] = "fact"
    replaces: UUID | None = None


class ImportIn(BaseModel):
    facts: Annotated[list[KeptFact], Field(min_length=1, max_length=bring.MAX_FACTS)]


class ImportOut(BaseModel):
    saved: int
    known: int
    refused: int


@router.post("/api/v1/memories/import/read", response_model=FoundOut)
async def read_import(body: Pasted, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")) -> FoundOut:
    """The separate facts in what another assistant wrote. Saves nothing. Counts as one message."""
    user_id = _user_id(request, x_user_id)
    if not user_id:
        raise HTTPException(status_code=401, detail="user_id required")
    if not body.text.strip():
        raise HTTPException(status_code=422, detail="Paste the other assistant’s answer first.")
    store = _store(request)
    try:
        async with one_message(request.app.state, user_id, None, "memory_import") as llm:
            facts, left_out = await bring.split(llm, body.text)
            facts = await bring.compare(store, user_id, facts)
    except bring.BringError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return FoundOut(facts=[FoundFact(**vars(f)) for f in facts], left_out=left_out)


@router.post("/api/v1/memories/import", response_model=ImportOut)
async def save_import(body: ImportIn, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")) -> ImportOut:
    """Save the facts the user ticked, for the main bot."""
    user_id = _user_id(request, x_user_id)
    if not user_id:
        raise HTTPException(status_code=401, detail="user_id required")
    with usage_scope("memory_import", user_id=user_id):
        saved, known, refused = await bring.save(
            _store(request), user_id, [(f.content, f.kind, str(f.replaces) if f.replaces else None) for f in body.facts]
        )
    return ImportOut(saved=saved, known=known, refused=refused)


@router.patch("/api/v1/memories/{memory_id}", response_model=MemoryItem)
async def update_memory(
    memory_id: str,
    body: MemoryPatch,
    request: Request,
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
) -> MemoryItem:
    user_id = _user_id(request, x_user_id)
    if not user_id:
        raise HTTPException(status_code=401, detail="user_id required")
    store = _store(request)
    with usage_scope("memory_edit", user_id=user_id):
        status = await store.update_content(user_id, memory_id, body.content.strip())
    if status == "missing":
        raise HTTPException(status_code=404, detail="memory not found")
    if status == "pending_embed":
        jobs = getattr(request.app.state, "jobs", None)
        if jobs is not None:
            from datetime import datetime, timezone

            await jobs.enqueue(
                kind="memory_embed",
                user_id=user_id,
                run_at=datetime.now(timezone.utc),
                payload={"memory_id": memory_id},
                dedupe_key=f"memory_embed:{memory_id}",
            )
    row = await store.get(user_id, memory_id)
    if row is None:
        raise HTTPException(status_code=404, detail="memory not found")
    return _item(row)


@router.delete("/api/v1/memories/{memory_id}")
async def delete_memory(
    memory_id: str,
    request: Request,
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
) -> dict:
    user_id = _user_id(request, x_user_id)
    if not user_id:
        raise HTTPException(status_code=401, detail="user_id required")
    deleted = await _store(request).delete(user_id, memory_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="memory not found")
    return {"deleted": memory_id}


@router.delete("/api/v1/memories")
async def forget_everything(
    request: Request,
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
    bot_id: str | None = Query(default=None, max_length=100),
) -> dict:
    """One bot's memories, or with no bot_id everything saved for this user."""
    user_id = _user_id(request, x_user_id)
    if not user_id:
        raise HTTPException(status_code=401, detail="user_id required")
    store = _store(request)
    if bot_id:
        scope = await scope_for(request, user_id, bot_id)
        if scope is None:
            raise HTTPException(status_code=400, detail="Leave out bot_id to forget everything.")
        store = store.for_bot(scope)
    count = await store.forget_all(user_id)
    return {"deleted": count}
