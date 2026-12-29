# Payments setup (Razorpay)

Daily limits work without any of this. These steps turn on paid plans.

1. Create a Razorpay account and make sure **Subscriptions** is available on it. Stay in **Test mode** for now.
2. In the dashboard, generate API keys. Put them in `.env` as `RAZORPAY_KEY_ID` and `RAZORPAY_KEY_SECRET`.
3. Create the plans (from the `python` folder):

   ```bash
   .venv/bin/python -m jarvis_ai.billing.setup
   ```

   Copy the lines it prints into `.env`. `RAZORPAY_PLAN_MAX` is only used once making videos is on: `docs/Video_Setup.md`. To add a plan later, put its name after the command, such as `max`. Run it once per mode: test and live plans are separate.
4. Add a webhook in the dashboard:
   - URL: `https://<your public address>/api/v1/billing/webhook`
   - Secret: long random text (`openssl rand -hex 32`), also saved as `RAZORPAY_WEBHOOK_SECRET`
   - Events: every `subscription.*` event

   Razorpay can't reach `localhost`, so on your own machine you need a tunnel. First payments work
   without one, because the page confirms them itself; renewals and failed payments need the webhook.
5. Restart Jarvis, open **Settings → Plans** and pay with one of
   [Razorpay's test cards](https://razorpay.com/docs/payments/subscriptions/integration-guide/).
6. To go live, repeat steps 2 to 4 in Live mode with the live keys.

## Changing prices or limits

Both are in `python/jarvis_ai/billing/plans.py`. After changing a **price**, run step 3 again, with the plan’s
name after the command, and replace its id. Jarvis refuses to start a payment if Razorpay's price differs from the page. People who
already pay keep their old price.

## How it behaves

- Jarvis never sees card or UPI details; Razorpay's window collects them.
- Cancelling keeps the plan until the paid month ends.
- Changing plan starts a new subscription and ends the old one at once. Unused days are not refunded.
- If a renewal fails, access continues for up to 4 days after the paid month while Razorpay retries.
