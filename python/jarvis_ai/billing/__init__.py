"""Plans, daily limits and paid subscriptions."""

import logging

from jarvis_ai.billing.plans import BillingError, PlanLimitError
from jarvis_ai.billing.razorpay import Razorpay
from jarvis_ai.billing.service import Billing
from jarvis_ai.billing.store import BillingRepository, InMemoryBillingStore
from jarvis_ai.config.settings import Settings

logger = logging.getLogger(__name__)


def build_billing(settings: Settings, pool=None, model_keys=None) -> Billing:
    """Limits always work. Payments need every Razorpay setting but the Max plan's, which only sells that plan."""
    needed = {
        "RAZORPAY_KEY_ID": settings.razorpay_key_id,
        "RAZORPAY_KEY_SECRET": settings.razorpay_key_secret,
        "RAZORPAY_WEBHOOK_SECRET": settings.razorpay_webhook_secret,
        "RAZORPAY_PLAN_OWN_KEY": settings.razorpay_plan_own_key,
        "RAZORPAY_PLAN_PRO": settings.razorpay_plan_pro,
    }
    missing = [name for name, value in needed.items() if not value]
    razorpay = None
    if not missing:
        razorpay = Razorpay(settings.razorpay_key_id, settings.razorpay_key_secret, settings.razorpay_webhook_secret)
    elif len(missing) < len(needed):
        logger.error("payments are off: %s not set", ", ".join(missing))
    return Billing(
        BillingRepository(pool) if pool is not None else InMemoryBillingStore(),
        razorpay=razorpay,
        plan_ids={k: v for k, v in (("own_key", settings.razorpay_plan_own_key), ("pro", settings.razorpay_plan_pro), ("max", settings.razorpay_plan_max)) if v},
        model_keys=model_keys,
        limits_on=settings.plan_limits_enabled,
        zone=settings.plan_limits_timezone,
    )


__all__ = ["Billing", "BillingError", "PlanLimitError", "build_billing"]
