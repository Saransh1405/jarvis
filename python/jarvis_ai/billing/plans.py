"""What each plan costs and allows. Change prices and limits here.

After changing a price, create new Razorpay plans: python -m jarvis_ai.billing.setup
"""

from dataclasses import dataclass


class PlanLimitError(Exception):
    """The user has used up something for today. Worded for them."""


class BillingError(Exception):
    """A payment problem, worded so it can be shown to the user."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class Plan:
    id: str
    name: str
    price_inr: int  # per month
    messages: int  # per day, like the next three
    searches: int
    tasks: int
    retries: int
    routines: int  # turned on at the same time, not per day
    browser_hours: int = 0  # per month

    def limit(self, kind: str) -> int:
        return {"message": self.messages, "search": self.searches, "task": self.tasks, "retry": self.retries}[kind]


PLANS = {
    p.id: p
    for p in (
        Plan("free", "Free", 0, messages=20, searches=3, tasks=2, retries=3, routines=2),
        # The higher limits only apply while the user's own key is in use; see Billing.allowance.
        Plan("own_key", "Own key", 199, messages=300, searches=20, tasks=10, retries=20, routines=10),
        Plan("pro", "Pro", 499, messages=100, searches=20, tasks=10, retries=10, routines=30, browser_hours=5),
    )
}
FREE = PLANS["free"]
