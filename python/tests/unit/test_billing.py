"""Plan limits, and subscriptions against a fake Razorpay."""

import hashlib
import hmac
import json
import time
from datetime import timedelta

import httpx
import openai
import pytest
from fastapi.testclient import TestClient

from jarvis_ai.api.main import app
from jarvis_ai.billing import build_billing
from jarvis_ai.billing.plans import PLANS, BillingError, PlanLimitError
from jarvis_ai.billing.razorpay import Razorpay
from jarvis_ai.billing.service import Billing, _now
from jarvis_ai.billing.store import InMemoryBillingStore, Subscription
from jarvis_ai.config.settings import Settings
from jarvis_ai.llm import patience
from jarvis_ai.llm.stub import StubLLMProvider
from jarvis_ai.orchestrator.orchestrator import Orchestrator

SECRET, HOOK = "test-secret", "test-hook"
MONTH = 30 * 86400


class FakeRazorpay:
    def __init__(self) -> None:
        self.subs: dict[str, dict] = {}
        self.amount = {"plan_own": 19900, "plan_pro": 49900}
        self.down = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"].startswith("Basic ")
        if self.down:
            return httpx.Response(500, json={})
        _, _, kind, *rest = request.url.path.split("/")
        body = json.loads(request.content) if request.content else {}
        if kind == "plans":
            item = {"amount": self.amount[rest[0]], "currency": "INR"}
            return httpx.Response(200, json={"id": rest[0], "period": "monthly", "interval": 1, "item": item})
        if not rest:
            sub = {"id": f"sub_{len(self.subs) + 1}", "plan_id": body["plan_id"], "status": "created", "current_end": None}
            self.subs[sub["id"]] = sub
            return httpx.Response(200, json=sub)
        sub = self.subs[rest[0]]
        if rest[1:] == ["cancel"]:
            if sub["status"] == "cancelled":
                return httpx.Response(400, json={"error": "already cancelled"})
            if not body["cancel_at_cycle_end"]:
                sub["status"] = "cancelled"
        return httpx.Response(200, json=sub)

    def pay(self, sub_id: str) -> None:
        self.subs[sub_id].update(status="active", current_end=int(time.time()) + MONTH)


class Keys:
    on = False

    async def in_use(self, user_id: str) -> bool:
        return self.on


@pytest.fixture
def rzp() -> FakeRazorpay:
    return FakeRazorpay()


@pytest.fixture
def billing(rzp) -> Billing:
    client = httpx.AsyncClient(transport=httpx.MockTransport(rzp))
    return Billing(
        InMemoryBillingStore(),
        razorpay=Razorpay("rzp_test", SECRET, HOOK, client),
        plan_ids={"own_key": "plan_own", "pro": "plan_pro"},
        model_keys=Keys(),
    )


def sign(text: str, secret: str = SECRET) -> str:
    return hmac.new(secret.encode(), text.encode(), hashlib.sha256).hexdigest()


async def buy(billing, rzp, plan="pro", user="u") -> str:
    sub_id = (await billing.checkout(user, plan))["subscription_id"]
    rzp.pay(sub_id)
    await billing.confirm(user, sub_id, "pay_1", sign(f"pay_1|{sub_id}"))
    return sub_id


# ---------- limits ----------


@pytest.mark.asyncio
async def test_daily_limit_and_refund(billing) -> None:
    tickets = [await billing.take("u", "search") for _ in range(3)]
    with pytest.raises(PlanLimitError, match="all 3 web searches for today on the Free plan"):
        await billing.take("u", "search")
    await billing.give_back(tickets[0])
    await billing.take("u", "search")
    await billing.take("other", "search")
    assert (await billing.overview("u"))["today"]["searches"] == {"used": 3, "limit": 3}


@pytest.mark.asyncio
async def test_chat_stops_at_the_limit_and_failures_are_free(billing, monkeypatch) -> None:
    monkeypatch.setattr(patience, "CHAT_WAITS", (0.0,))

    class Broken(StubLLMProvider):
        async def agent_turn(self, messages, tools):
            raise openai.APIConnectionError(request=httpx.Request("POST", "https://x"))

    broken = Orchestrator(llm=Broken(), billing=billing)
    assert (await broken.chat("hi", None, user_id="u"))["status_code"] == 503
    assert '"error"' in [e async for e in broken.stream_chat("hi", None, user_id="u")][-1]
    assert (await billing.overview("u"))["today"]["messages"]["used"] == 0

    orch = Orchestrator(llm=StubLLMProvider(), billing=billing)
    for _ in range(20):
        assert "status_code" not in await orch.chat("hi", None, user_id="u")
    result = await orch.chat("hi", None, user_id="u")
    assert result["status_code"] == 402 and "all 20 messages" in result["error"]
    last = json.loads([e async for e in orch.stream_chat("hi", None, user_id="u")][-1])
    assert (last["type"], last["status_code"]) == ("error", 402)


@pytest.mark.asyncio
async def test_limits_can_be_off() -> None:
    billing = Billing(InMemoryBillingStore(), limits_on=False)
    for _ in range(50):
        assert await billing.take("u", "message") is None


@pytest.mark.asyncio
async def test_own_key_limits_need_the_key_in_use(billing, rzp) -> None:
    await buy(billing, rzp, "own_key")
    seen = await billing.overview("u")
    assert (seen["plan"], seen["own_key_needed"], seen["today"]["messages"]["limit"]) == ("own_key", True, 20)
    billing._model_keys.on = True
    seen = await billing.overview("u")
    assert (seen["own_key_needed"], seen["today"]["messages"]["limit"]) == (False, 300)


# ---------- subscriptions ----------


@pytest.mark.asyncio
async def test_buying_a_plan(billing, rzp) -> None:
    order = await billing.checkout("u", "pro")
    assert order == {"key_id": "rzp_test", "subscription_id": "sub_1", "name": "Pro"}
    assert (await billing.checkout("u", "pro"))["subscription_id"] == "sub_1"  # a second tab can't pay twice
    assert (await billing.overview("u"))["plan"] == "free"
    for user, signature in [("u", "forged"), ("other", sign("pay_1|sub_1"))]:
        with pytest.raises(BillingError, match="couldn’t confirm"):
            await billing.confirm(user, "sub_1", "pay_1", signature)
    # A real signature is not enough on its own: Razorpay must say the subscription is active.
    await billing.confirm("u", "sub_1", "pay_1", sign("pay_1|sub_1"))
    assert (await billing.overview("u"))["plan"] == "free"
    rzp.pay("sub_1")
    seen = await billing.overview("u")  # the page finds out even if the webhook is late
    assert (seen["plan"], seen["today"]["messages"]["limit"]) == ("pro", 100) and seen["renews_at"]
    with pytest.raises(BillingError, match="already have"):
        await billing.checkout("u", "pro")


@pytest.mark.asyncio
async def test_changing_plan_ends_the_old_one(billing, rzp) -> None:
    old = await buy(billing, rzp, "own_key")
    new = (await billing.checkout("u", "pro"))["subscription_id"]
    assert rzp.subs[old]["status"] == "active"  # nothing changes until the new one is paid
    rzp.pay(new)
    event = {"payload": {"subscription": {"entity": {"id": new}}}}
    await billing.webhook(event)
    await billing.webhook(event)  # repeats are harmless
    assert rzp.subs[old]["status"] == "cancelled" and rzp.subs[new]["status"] == "active"
    assert (await billing.overview("u"))["plan"] == "pro"


@pytest.mark.asyncio
async def test_cancel_keeps_the_paid_month(billing, rzp) -> None:
    sub_id = await buy(billing, rzp)
    await billing.cancel("u")
    seen = await billing.overview("u")
    assert (seen["plan"], seen["cancelled"], rzp.subs[sub_id]["status"]) == ("pro", True, "active")
    rzp.subs[sub_id]["status"] = "cancelled"
    await billing.webhook({"payload": {"subscription": {"entity": {"id": sub_id}}}})
    assert (await billing.overview("u"))["plan"] == "free"
    with pytest.raises(BillingError, match="don’t have a paid plan"):
        await billing.cancel("u")


@pytest.mark.asyncio
async def test_failed_renewal(billing, rzp) -> None:
    sub_id = await buy(billing, rzp)
    event = {"payload": {"subscription": {"entity": {"id": sub_id}}}}
    rzp.subs[sub_id]["status"] = "pending"
    await billing.webhook(event)
    seen = await billing.overview("u")
    assert (seen["plan"], seen["payment_failed"]) == ("pro", True)
    rzp.subs[sub_id]["status"] = "halted"
    await billing.webhook(event)
    assert (await billing.overview("u"))["plan"] == "free"


@pytest.mark.asyncio
async def test_missed_webhooks(billing, rzp) -> None:
    async def expire(sub_id):
        sub = await billing._store.get(sub_id)
        await billing._store.save(Subscription(sub.id, "u", "pro", "active", _now() - timedelta(days=5)))
        billing._rechecked.clear()

    sub_id = await buy(billing, rzp)
    await expire(sub_id)  # it renewed at Razorpay, but we never heard
    assert (await billing.allowance("u"))[0].id == "pro"
    await expire(sub_id)
    rzp.down = True  # can't ask: no paid access, but chat still works on Free
    assert (await billing.allowance("u"))[0].id == "free"
    await billing.take("u", "message")


@pytest.mark.asyncio
async def test_price_must_match_the_page(billing, rzp) -> None:
    rzp.amount["plan_pro"] = 99900
    with pytest.raises(BillingError, match="didn’t start a payment"):
        await billing.checkout("u", "pro")
    assert rzp.subs == {}


@pytest.mark.asyncio
async def test_old_unpaid_checkout_is_not_reused_after_a_price_change(billing, rzp) -> None:
    await billing.checkout("u", "pro")
    rzp.subs["sub_1"]["plan_id"] = "plan_old_price"
    assert (await billing.checkout("u", "pro"))["subscription_id"] == "sub_2"


def test_routes(billing, rzp) -> None:
    base, headers = "/api/v1/billing", {"X-User-ID": "u"}
    with TestClient(app) as client:
        assert client.get(base, headers=headers).json()["payments"] is False
        assert client.post(f"{base}/checkout", json={"plan": "pro"}, headers=headers).status_code == 503
        app.state.billing = billing
        assert client.get(base).status_code == 401
        assert client.post(f"{base}/checkout", json={"plan": "free"}, headers=headers).status_code == 422
        sub_id = client.post(f"{base}/checkout", json={"plan": "pro"}, headers=headers).json()["subscription_id"]
        rzp.pay(sub_id)
        body = json.dumps({"payload": {"subscription": {"entity": {"id": sub_id}}}})

        def hook(signature):
            return client.post(f"{base}/webhook", content=body, headers={"X-Razorpay-Signature": signature}).status_code

        assert hook("") == hook(sign(body)) == hook("é".encode()) == 400  # missing, wrong secret, junk
        rzp.down = True
        assert hook(sign(body, HOOK)) == 502  # so Razorpay sends it again
        rzp.down = False
        assert hook(sign(body, HOOK)) == 200
        seen = client.get(base, headers=headers).json()
        assert seen["plan"] == "pro" and [p["price_inr"] for p in seen["plans"]] == [0, 199, 499]
        assert client.post(f"{base}/cancel", headers=headers).json()["cancelled"] is True


def test_task_limit_over_http() -> None:
    headers = {"X-User-ID": "task-user"}
    with TestClient(app) as client:
        codes = [client.post("/api/v1/tasks", json={"request": "2+2"}, headers=headers).status_code for _ in range(3)]
    assert codes == [201, 201, 402]


def test_payments_need_every_setting() -> None:
    assert build_billing(Settings(razorpay_key_id="x"))._razorpay is None
    assert PLANS["free"].price_inr == 0
