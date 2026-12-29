"""Plans, daily limits and subscriptions.

Razorpay decides who has paid. Every change here starts by asking Razorpay for the subscription's
current state, so webhooks can arrive late, twice or out of order.
"""

import asyncio
import logging
import time
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from jarvis_ai.billing.plans import FREE, PLANS, BillingError, Plan, PlanLimitError
from jarvis_ai.billing.store import Subscription

logger = logging.getLogger(__name__)

PAID = ("active", "pending")  # pending: a renewal failed and Razorpay is retrying it
ENDED = ("cancelled", "completed", "expired")
GRACE = timedelta(days=4)  # keep access while a renewal is retried or its webhook is late
RECHECK_SECONDS = 600
_WORDS = {"message": "messages", "search": "web searches", "task": "background tasks", "retry": "task retries"}


@dataclass(frozen=True)
class Ticket:
    """One counted use, so it can be given back if the work failed."""

    user_id: str
    day: date
    kind: str
    amount: int = 1


@dataclass(frozen=True)
class FileLimits:
    plan: Plan
    largest: int  # bytes
    space: int | None  # bytes; None = no limit
    pages: int
    more: str = ""  # to end a message about a limit with, when a bigger plan has more


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Billing:
    def __init__(
        self,
        store,
        *,
        razorpay=None,
        plan_ids: dict[str, str] | None = None,
        model_keys=None,
        limits_on: bool = True,
        zone: str = "Asia/Kolkata",
    ) -> None:
        self._store = store
        self._razorpay = razorpay
        self._plan_ids = plan_ids or {}
        self._model_keys = model_keys
        self._limits_on = limits_on
        self._zone = ZoneInfo(zone)
        self._lock = asyncio.Lock()
        self._rechecked: dict[str, float] = {}
        self._priced: set[str] = set()
        self.files_on = False  # set by build_files when storage is set up
        self.images_on = False  # set by build_images when making pictures is set up
        self.recordings_on = False  # set by build_recordings when listening to them is set up
        self.videos_on = False  # set by build_videos when making videos is set up
        self.browsers = None  # set by build_browsers when the browser is set up

    # ---------- limits ----------

    async def take(self, user_id: str | None, kind: str) -> Ticket | None:
        """Count one use, or raise PlanLimitError when today's are used up."""
        if not self._limits_on or not user_id:
            return None
        plan, allowance = await self.allowance(user_id)
        ticket = Ticket(user_id, self._today(), kind)
        if await self._store.take(user_id, ticket.day, kind, allowance.limit(kind)):
            return ticket
        words = f"You’ve used all {allowance.limit(kind)} {_WORDS[kind]} for today on the {plan.name} plan."
        if plan.id == "own_key" and allowance is FREE:
            raise PlanLimitError(f"{words} Its higher limits need your own API key: turn it on in Settings, AI model.")
        raise PlanLimitError(f"{words} You get more after midnight, or you can change plan in Settings, Plans.")

    async def take_image(self, user_id: str) -> Ticket | None:
        """Count one picture this month, or raise PlanLimitError."""
        return await self._take_this_month(user_id, "image", 1, lambda p: p.images, "images")

    async def take_recording(self, user_id: str, minutes: int) -> Ticket | None:
        """Count minutes of a recording this month, or raise PlanLimitError."""
        return await self._take_this_month(user_id, "recording", minutes, lambda p: p.recording_minutes, "minutes of recordings")

    async def take_video(self, user_id: str) -> Ticket | None:
        """Count one video this month, or raise PlanLimitError."""
        if self._limits_on and not (await self.allowance(user_id))[1].videos:
            raise PlanLimitError("Making videos comes with the Max plan. You can change plan in Settings, Plans.")
        return await self._take_this_month(user_id, "video", 1, lambda p: p.videos, "videos")

    async def _take_this_month(self, user_id: str, kind: str, amount: int, limit_of, name: str) -> Ticket | None:
        if not self._limits_on:
            return None
        plan, allowance = await self.allowance(user_id)
        limit = limit_of(allowance)
        ticket = Ticket(user_id, self.month_start().date(), kind, amount)  # the month's count is kept on its first day
        if await self._store.take(user_id, ticket.day, kind, limit, amount):
            return ticket
        left = limit - (await self._store.used(user_id, ticket.day)).get(kind, 0)
        words = f"You’ve used all {limit} {name} for this month on the {plan.name} plan."
        if amount > 1 and left > 0:
            words = f"That takes {amount} {name}, and you have {left} of {limit} left this month on the {plan.name} plan."
        if plan.id == "own_key" and allowance is FREE:
            raise PlanLimitError(f"{words} Its higher limits need your own API key: turn it on in Settings, AI model.")
        more = ", or you can change plan in Settings, Plans" if self._bigger(plan) else ""
        raise PlanLimitError(f"{words} You get more on the 1st{more}.")

    async def longest_recording(self, user_id: str) -> int:
        """Minutes. Listening costs AI, so this follows the limits that apply right now."""
        return ((await self.allowance(user_id))[1] if self._limits_on else PLANS["max"]).longest_recording

    def _offered(self) -> list[Plan]:
        """Max is for making videos, so it needs those, and its own Razorpay plan where payments are on."""
        max_on = self.videos_on and (self._razorpay is None or "max" in self._plan_ids)
        return [p for p in PLANS.values() if p.id != "max" or max_on]

    def _bigger(self, plan: Plan) -> bool:
        return any(p.price_inr > plan.price_inr for p in self._offered())

    async def check_routines(self, user_id: str, active: int) -> None:
        """Raises PlanLimitError when there is no room for one more."""
        if not self._limits_on:
            return
        plan, allowance = await self.allowance(user_id)
        if active >= allowance.routines:
            words = f"The {plan.name} plan runs up to {allowance.routines} routines at a time."
            if plan.id == "own_key" and allowance is FREE:
                words = f"You can run {allowance.routines} routines until your own API key is turned on in Settings, AI model."
            raise PlanLimitError(f"{words} Pause one, or change plan in Settings, Plans.")

    async def browser_seconds(self, user_id: str) -> int | None:
        """This month's browser time on the user's plan. None = no limit."""
        if not self._limits_on:
            return None
        return (await self.allowance(user_id))[1].browser_hours * 3600

    async def file_limits(self, user_id: str) -> FileLimits:
        """Space comes with the plan they pay for. Pages cost AI, so those follow the limits that apply right now."""
        if not self._limits_on:
            return FileLimits(PLANS["max"], PLANS["max"].file_mb * 1_000_000, None, 100)
        plan, allowance = await self.allowance(user_id)
        more = " You can change plan in Settings, Plans." if self._bigger(plan) else ""
        return FileLimits(plan, plan.file_mb * 1_000_000, plan.space_mb * 1_000_000, allowance.pages, more)

    def month_start(self) -> datetime:
        return datetime.now(self._zone).replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    async def give_back(self, ticket: Ticket | None) -> None:
        if ticket is not None:
            await self._store.give_back(ticket.user_id, ticket.day, ticket.kind, ticket.amount)

    async def allowance(self, user_id: str) -> tuple[Plan, Plan]:
        """(the plan they pay for, the plan whose limits apply right now)."""
        sub = await self._paid(user_id)
        plan = PLANS[sub.plan] if sub else FREE
        # Own key is priced for people who pay their AI provider, so Jarvis's own model stays at Free limits.
        if plan.id == "own_key" and not (self._model_keys and await self._model_keys.in_use(user_id)):
            return plan, FREE
        return plan, plan

    def _today(self) -> date:
        return datetime.now(self._zone).date()

    async def _paid(self, user_id: str) -> Subscription | None:
        for sub in await self._store.list(user_id):
            if sub.status not in PAID:
                continue
            if self._current(sub):
                return sub
            # Paid up to a date that has passed: maybe a missed webhook. Ask, but not on every message.
            if self._razorpay and time.monotonic() - self._rechecked.get(sub.id, -RECHECK_SECONDS) >= RECHECK_SECONDS:
                self._rechecked[sub.id] = time.monotonic()
                try:
                    sub = await self._sync(sub.id) or sub
                except BillingError:
                    continue
                if sub.status in PAID and self._current(sub):
                    return sub
        return None

    @staticmethod
    def _current(sub: Subscription) -> bool:
        return sub.current_end is None or sub.current_end + GRACE > _now()

    # ---------- subscriptions ----------

    async def overview(self, user_id: str) -> dict:
        newest = next(iter(await self._store.list(user_id)), None)
        if newest and newest.status in ("created", "authenticated") and newest.created_at > _now() - timedelta(days=2):
            try:  # just paid, and the webhook may not be here yet
                await self._sync(newest.id)
            except BillingError:
                logger.warning("could not refresh subscription %s", newest.id)
        plan, allowance = await self.allowance(user_id)
        sub = await self._paid(user_id)
        used = await self._store.used(user_id, self._today())
        month = await self._store.used(user_id, self.month_start().date())
        shown = [p for p in PLANS.values() if p in self._offered() or p.id == plan.id]
        return {
            "payments": self._razorpay is not None,
            "limits_on": self._limits_on,
            "plan": plan.id,
            "own_key_needed": plan.id == "own_key" and allowance is FREE,
            "renews_at": sub.current_end.isoformat() if sub and sub.current_end else None,
            "cancelled": bool(sub and sub.cancel_at_end),
            "payment_failed": bool(sub and sub.status == "pending"),
            "today": {
                "messages": {"used": used.get("message", 0), "limit": allowance.messages},
                "searches": {"used": used.get("search", 0), "limit": allowance.searches},
                "tasks": {"used": used.get("task", 0), "limit": allowance.tasks},
            },
            "browser": {
                "used": round(await self.browsers.used_seconds(user_id) / 60),
                "limit": allowance.browser_hours * 60,
            }
            if self.browsers is not None
            else None,
            "images": {"used": month.get("image", 0), "limit": allowance.images} if self.images_on else None,
            "recordings": {"used": month.get("recording", 0), "limit": allowance.recording_minutes} if self.recordings_on else None,
            "videos": {"used": month.get("video", 0), "limit": allowance.videos} if self.videos_on else None,
            "plans": [
                {
                    "id": p.id,
                    "name": p.name,
                    "price_inr": p.price_inr,
                    "messages": p.messages,
                    "searches": p.searches,
                    "tasks": p.tasks,
                    "routines": p.routines,
                    "browser_hours": p.browser_hours if self.browsers is not None else 0,
                    "file_mb": p.file_mb if self.files_on else 0,
                    "space_mb": p.space_mb if self.files_on else 0,
                    "pages": p.pages if self.files_on else 0,
                    "images": p.images if self.images_on else 0,
                    "recording_minutes": p.recording_minutes if self.recordings_on else 0,
                    "longest_recording": p.longest_recording if self.recordings_on else 0,
                    "videos": p.videos if self.videos_on else 0,
                }
                for p in shown
            ],
        }

    async def checkout(self, user_id: str, plan_id: str) -> dict:
        """Start a subscription. The browser finishes it in Razorpay's own payment window."""
        api = self._api()
        plan = PLANS[plan_id]
        if plan not in self._offered():
            raise BillingError(f"The {plan.name} plan isn’t available yet.", 503)
        await self._check_price(plan)
        async with self._lock:
            subs = await self._store.list(user_id)
            for sub in subs:
                if sub.status in PAID and sub.plan == plan.id and self._current(sub):
                    raise BillingError(f"You already have the {plan.name} plan.", 409)
            # Reopen an unpaid one, so two open tabs can't pay twice.
            waiting = next((s for s in subs if s.status == "created" and s.plan == plan.id), None)
            if waiting:
                entity = await api.subscription(waiting.id)
                if entity.get("status") in ENDED or entity.get("plan_id") != self._plan_ids[plan.id]:
                    waiting = None  # cancelled at Razorpay, or from before a price change
                elif entity.get("status") != "created":
                    raise BillingError("Your last payment is still being confirmed. Reload in a minute.", 409)
            if waiting is None:
                entity = await api.subscribe(self._plan_ids[plan.id], user_id)
                waiting = Subscription(id=entity["id"], user_id=user_id, plan=plan.id, status=entity["status"])
                await self._store.save(waiting)
        return {"key_id": api.key_id, "subscription_id": waiting.id, "name": plan.name}

    async def confirm(self, user_id: str, sub_id: str, payment_id: str, signature: str) -> None:
        """The browser says the payment went through. Check it with Razorpay."""
        sub = await self._store.get(sub_id)
        if sub is None or sub.user_id != user_id or not self._api().payment_signed(payment_id, sub.id, signature):
            raise BillingError("I couldn’t confirm that payment.")
        await self._sync(sub.id)

    async def cancel(self, user_id: str) -> None:
        api = self._api()
        sub = await self._paid(user_id)
        if sub is None:
            raise BillingError("You don’t have a paid plan to cancel.", 409)
        if sub.cancel_at_end:
            return
        # With a renewal failing there is no paid time left to keep, so stop it now.
        at_end = sub.status == "active"
        await api.cancel(sub.id, at_period_end=at_end)
        if at_end:
            await self._store.save(replace(sub, cancel_at_end=True))
        else:
            await self._sync(sub.id)

    def webhook_signed(self, body: bytes, signature: str) -> bool:
        return self._api().webhook_signed(body, signature)

    async def webhook(self, event: dict) -> None:
        payload = event.get("payload") or {}
        sub_id = ((payload.get("subscription") or {}).get("entity") or {}).get("id")
        if sub_id and await self._sync(str(sub_id)) is None:
            logger.info("webhook for a subscription that isn't ours")

    async def _sync(self, sub_id: str) -> Subscription | None:
        """Copy the subscription's state from Razorpay. Safe to repeat."""
        api = self._api()
        async with self._lock:
            sub = await self._store.get(sub_id)
            if sub is None:
                return None
            entity = await api.subscription(sub_id)
            end = entity.get("current_end")
            fresh = replace(
                sub,
                status=str(entity["status"]),
                current_end=datetime.fromtimestamp(end, timezone.utc) if end else None,
            )
            if fresh.status in PAID and sub.status not in PAID:
                # A new plan replaces any other one. Done before saving, so a failure here is retried.
                for other in await self._store.list(sub.user_id):
                    if other.id != sub.id and other.status not in ENDED:
                        await self._stop(other)
            await self._store.save(fresh)
            return fresh

    async def _stop(self, sub: Subscription) -> None:
        api = self._api()
        entity = await api.subscription(sub.id)
        if entity.get("status") not in ENDED:
            entity = await api.cancel(sub.id, at_period_end=False)
        await self._store.save(replace(sub, status=str(entity["status"])))

    async def _check_price(self, plan: Plan) -> None:
        """Never charge an amount different from the one on the page."""
        if plan.id in self._priced:
            return
        found = await self._api().plan(self._plan_ids[plan.id])
        item = found.get("item") or {}
        actual = (item.get("amount"), item.get("currency"), found.get("period"), found.get("interval"))
        if actual != (plan.price_inr * 100, "INR", "monthly", 1):
            logger.error("Razorpay plan for %s is %s but plans.py says %s INR a month", plan.id, actual, plan.price_inr)
            raise BillingError("This plan isn’t set up correctly yet, so I didn’t start a payment.", 503)
        self._priced.add(plan.id)

    def _api(self):
        if self._razorpay is None:
            raise BillingError("Payments aren’t set up on this server yet.", 503)
        return self._razorpay

    async def aclose(self) -> None:
        if self._razorpay is not None:
            await self._razorpay.aclose()
