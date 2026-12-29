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
    file_mb: int = 10  # the largest file
    space_mb: int = 200  # all their files together
    pages: int = 20  # of PDFs and images one message may bring to the model; an image is one page
    images: int = 0  # made per month; each costs us about ₹3
    recording_minutes: int = 0  # of audio and video listened to per month; each costs us about ₹0.30
    longest_recording: int = 0  # minutes
    videos: int = 0  # made per month, up to 10 seconds each; one that long costs us about ₹62

    def limit(self, kind: str) -> int:
        return {"message": self.messages, "search": self.searches, "task": self.tasks, "retry": self.retries}[kind]


PLANS = {
    p.id: p
    for p in (
        Plan(
            "free", "Free", 0, messages=20, searches=3, tasks=2, retries=3, routines=2, file_mb=10, space_mb=200, pages=20, images=2,
            recording_minutes=10, longest_recording=10,
        ),
        # The higher limits only apply while the user's own key is in use; see Billing.allowance.
        Plan(
            "own_key", "Own key", 199, messages=300, searches=20, tasks=10, retries=20, routines=10,
            file_mb=25, space_mb=2_000, pages=100, images=10, recording_minutes=60, longest_recording=30,
        ),
        Plan(
            "pro", "Pro", 499, messages=100, searches=20, tasks=10, retries=10, routines=30, browser_hours=5,
            file_mb=50, space_mb=10_000, pages=50, images=30, recording_minutes=120, longest_recording=60,
        ),
        # Only offered where making videos is set up. Used up in full, its videos, recordings and images cost us about ₹840.
        Plan(
            "max", "Max", 1499, messages=200, searches=50, tasks=20, retries=20, routines=50, browser_hours=10,
            file_mb=200, space_mb=25_000, pages=100, images=60, recording_minutes=600, longest_recording=120, videos=8,
        ),
    )
}
FREE = PLANS["free"]
