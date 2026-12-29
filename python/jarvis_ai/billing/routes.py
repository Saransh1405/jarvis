"""HTTP API for the Plans screen, and Razorpay's webhook."""

import json
from typing import Literal

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, Field

from jarvis_ai.billing.plans import BillingError
from jarvis_ai.billing.service import Billing

router = APIRouter(prefix="/api/v1/billing")


class CheckoutRequest(BaseModel):
    plan: Literal["own_key", "pro", "max"]


class ConfirmRequest(BaseModel):
    subscription_id: str = Field(..., min_length=1, max_length=100)
    payment_id: str = Field(..., min_length=1, max_length=100)
    signature: str = Field(..., min_length=1, max_length=200)


def _user_id(x_user_id: str | None) -> str:
    if not x_user_id:
        raise HTTPException(status_code=401, detail="user_id required")
    return x_user_id


def _billing(request: Request) -> Billing:
    return request.app.state.billing


def _http(exc: BillingError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=str(exc))


@router.get("")
async def overview(request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")) -> dict:
    return await _billing(request).overview(_user_id(x_user_id))


@router.post("/checkout")
async def checkout(
    body: CheckoutRequest, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")
) -> dict:
    user_id = _user_id(x_user_id)
    try:
        return await _billing(request).checkout(user_id, body.plan)
    except BillingError as exc:
        raise _http(exc) from None


@router.post("/confirm")
async def confirm(
    body: ConfirmRequest, request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")
) -> dict:
    user_id = _user_id(x_user_id)
    try:
        await _billing(request).confirm(user_id, body.subscription_id, body.payment_id, body.signature)
    except BillingError as exc:
        raise _http(exc) from None
    return await _billing(request).overview(user_id)


@router.post("/cancel")
async def cancel(request: Request, x_user_id: str | None = Header(default=None, alias="X-User-ID")) -> dict:
    user_id = _user_id(x_user_id)
    try:
        await _billing(request).cancel(user_id)
    except BillingError as exc:
        raise _http(exc) from None
    return await _billing(request).overview(user_id)


@router.post("/webhook")
async def webhook(request: Request, x_razorpay_signature: str = Header(default="")) -> dict:
    """Razorpay retries anything that isn't a 2xx, so a failed update is not lost."""
    body = await request.body()
    try:
        if not _billing(request).webhook_signed(body, x_razorpay_signature):
            raise HTTPException(status_code=400, detail="invalid signature")
        await _billing(request).webhook(json.loads(body))
    except BillingError as exc:
        raise _http(exc) from None
    return {"ok": True}
