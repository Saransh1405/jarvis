"""Create the paid plans in Razorpay: python -m jarvis_ai.billing.setup"""

import asyncio
import sys

from jarvis_ai.billing.plans import PLANS, BillingError
from jarvis_ai.billing.razorpay import Razorpay
from jarvis_ai.config.settings import Settings


async def main() -> None:
    settings = Settings()
    if not settings.razorpay_key_id or not settings.razorpay_key_secret:
        sys.exit("Set RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET in .env first.")
    api = Razorpay(settings.razorpay_key_id, settings.razorpay_key_secret)
    try:
        for plan in PLANS.values():
            if plan.price_inr:
                created = await api.create_plan(f"Jarvis {plan.name}", plan.price_inr)
                print(f"RAZORPAY_PLAN_{plan.id.upper()}={created['id']}")
    except BillingError as exc:
        sys.exit(str(exc))
    finally:
        await api.aclose()


if __name__ == "__main__":
    asyncio.run(main())
