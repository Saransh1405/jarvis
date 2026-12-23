"""The few Razorpay calls Jarvis needs. Card and UPI details never reach Jarvis."""

import hashlib
import hmac
import logging

import httpx

from jarvis_ai.billing.plans import BillingError

logger = logging.getLogger(__name__)

API = "https://api.razorpay.com/v1"
MONTHS = 120  # Razorpay's longest subscription is 10 years


class Razorpay:
    def __init__(
        self, key_id: str, key_secret: str, webhook_secret: str = "", client: httpx.AsyncClient | None = None
    ) -> None:
        self.key_id = key_id
        self._secret = key_secret
        self._webhook_secret = webhook_secret
        self._client = client or httpx.AsyncClient(timeout=20)

    async def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        try:
            response = await self._client.request(method, API + path, json=body, auth=(self.key_id, self._secret))
        except httpx.HTTPError as exc:
            logger.error("razorpay %s failed error=%s", method, type(exc).__name__)
            raise BillingError("The payment service didn’t answer. Try again in a moment.", 502) from None
        if response.status_code >= 400:
            logger.error("razorpay %s %s status=%s body=%s", method, path, response.status_code, response.text[:300])
            raise BillingError("The payment service couldn’t do that. Try again in a moment.", 502)
        return response.json()

    async def create_plan(self, name: str, price_inr: int) -> dict:
        item = {"name": name, "amount": price_inr * 100, "currency": "INR"}
        return await self._call("POST", "/plans", {"period": "monthly", "interval": 1, "item": item})

    async def plan(self, plan_id: str) -> dict:
        return await self._call("GET", f"/plans/{plan_id}")

    async def subscribe(self, plan_id: str, user_id: str) -> dict:
        body = {"plan_id": plan_id, "total_count": MONTHS, "quantity": 1, "notes": {"user_id": user_id}}
        return await self._call("POST", "/subscriptions", body)

    async def subscription(self, sub_id: str) -> dict:
        return await self._call("GET", f"/subscriptions/{sub_id}")

    async def cancel(self, sub_id: str, *, at_period_end: bool) -> dict:
        return await self._call("POST", f"/subscriptions/{sub_id}/cancel", {"cancel_at_cycle_end": at_period_end})

    def payment_signed(self, payment_id: str, sub_id: str, signature: str) -> bool:
        return _signed(f"{payment_id}|{sub_id}".encode(), self._secret, signature)

    def webhook_signed(self, body: bytes, signature: str) -> bool:
        return bool(self._webhook_secret) and _signed(body, self._webhook_secret, signature)

    async def aclose(self) -> None:
        await self._client.aclose()


def _signed(message: bytes, secret: str, signature: str) -> bool:
    expected = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), signature.encode())
