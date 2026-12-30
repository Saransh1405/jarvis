"""HTTP API for the Logins page. Passwords and keys only come in; nothing here sends one back."""

from typing import Literal

from fastapi import APIRouter, Header, HTTPException, Request, Response
from pydantic import BaseModel, SecretStr

from jarvis_ai.vault.service import Vault, VaultError

router = APIRouter(prefix="/api/v1/vault")


# Lengths are checked in the service: an error from here would repeat what was sent.
class ItemBody(BaseModel):
    kind: Literal["login", "key"]
    name: str
    address: str
    username: str = ""
    secret: SecretStr = SecretStr("")  # empty keeps the saved one
    send: str = ""
    field: str = ""
    bots: list[str] = []


class ImportBody(BaseModel):
    logins: SecretStr  # JSON: [{"name", "url", "username", "password"}]
    bots: list[str] = []


class DeleteBody(BaseModel):
    ids: list[str]


def _user(x_user_id: str | None) -> str:
    if not x_user_id:
        raise HTTPException(status_code=401, detail="user_id required")
    return x_user_id


def _vault(request: Request) -> Vault:
    vault = getattr(request.app.state, "vault", None)
    if vault is None:
        raise HTTPException(status_code=503, detail="Saving logins isn’t set up on this server yet.")
    return vault


async def _all(request: Request, user_id: str) -> dict:
    vault = getattr(request.app.state, "vault", None)
    return {"set_up": vault is not None, "items": await vault.list(user_id) if vault is not None else []}


@router.get("")
async def list_items(request: Request, response: Response, x_user_id: str | None = Header(default=None, alias="X-User-ID")) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return await _all(request, _user(x_user_id))


async def _save(request: Request, user_id: str, body: ItemBody, item_id: str | None) -> dict:
    try:
        await _vault(request).save(
            user_id, item_id=item_id, kind=body.kind, name=body.name, address=body.address, username=body.username,
            secret=body.secret.get_secret_value(), send=body.send, field=body.field, bots=body.bots,
        )
    except VaultError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return await _all(request, user_id)


@router.post("")
async def add_item(body: ItemBody, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")) -> dict:
    return await _save(request, _user(x_user_id), body, None)


@router.put("/{item_id}")
async def change_item(item_id: str, body: ItemBody, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")) -> dict:
    return await _save(request, _user(x_user_id), body, item_id)


@router.post("/import")
async def import_logins(body: ImportBody, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")) -> dict:
    user_id = _user(x_user_id)
    try:
        done = await _vault(request).import_json(user_id, body.logins.get_secret_value(), body.bots)
    except VaultError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {**await _all(request, user_id), **done}


@router.post("/delete")
async def delete_items(body: DeleteBody, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")) -> dict:
    user_id = _user(x_user_id)
    await _vault(request).delete(user_id, body.ids)
    return await _all(request, user_id)
