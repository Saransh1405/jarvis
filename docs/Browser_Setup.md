# Browser setup (Steel)

Lets bots open websites, press buttons and fill in forms during background tasks. Only the Pro plan has it.

1. Create an account at [steel.dev](https://steel.dev). The Launch plan has no monthly fee and starts with $30 of credit.
2. Create an API key **for one project** (an organization key also needs a project id, which Jarvis doesn't send).
3. In `.env`:

   ```
   BROWSER_PROVIDER=steel
   STEEL_API_KEY=<your key>
   ```
4. Install the new Python package and restart the API and the job worker:

   ```bash
   cd python && .venv/bin/pip install -e .
   ```

## Try it without Steel

Start a separate Chrome, then set `BROWSER_PROVIDER=local` and `BROWSER_LOCAL_URL=http://127.0.0.1:9222`:

```bash
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --remote-debugging-port=9222 --user-data-dir=/tmp/jarvis-chrome
```

Never use `local` on a real server: every user would share that one browser, and it can reach your private network.

## Cost and limits

- Hours per plan are `browser_hours` in `python/jarvis_ai/billing/plans.py` (Pro: 5 a month).
- One browser per user at a time, 5 minutes at most per session (`SESSION_SECONDS` in `browser/service.py`). Steel refuses sessions longer than the plan allows. A task that needs longer opens another, still signed in. Time the user spends in control counts too.
- It closes when the task ends. While waiting for the user's OK it stays open until the 5 minutes are up, which counts. After that the bot has to open the page and ask again.
- Steel is given the time that is left as a hard limit, so a crash can't run past the plan's hours.

## Watching and taking control

The computer page (`/computer`) shows the open browser live, what the bot did, and a **Take control** button.

- While the user is in control the bot does nothing. Its next move waits until they press **Hand back**.
- When a site needs a login, a payment, a code or a "prove you are human" check, the bot hands over by itself.
- With Steel the screen is Steel's live view. Its address works for anyone who has it, so it goes only to the browser's
  owner, is never logged, and responses with it are marked `no-store`. With `local` there is only a picture that
  refreshes; use the Chrome window itself.

Logins are kept in one Steel profile per user, shared by that user's bots. **Clear all logins** empties the saved
cookies and forgets the profile here. Steel has no way to delete a profile, but removes one that is unused for 30 days.

## Safety

- The bot can't press buttons that send, buy, book, save or agree to something without the user's OK. The approval shows
  the button and form as read from the page, and nothing is pressed if they changed since. These rules recognise
  English button words; other buttons they can't read also ask.
- What it does is kept for 30 days for the user to read, without anything that was typed.
- It never types passwords, one-time codes, or card, bank and ID numbers.
- It only opens front pages, addresses the user wrote and web search results; everything else is reached by clicking.
- Recording is off, and CAPTCHA solving and proxies are not used, so some sites will refuse it.
