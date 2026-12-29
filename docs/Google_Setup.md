# Google Calendar + Gmail

## Set it up (once per server)

1. In [Google Cloud Console](https://console.cloud.google.com/), create or pick a project.
2. Under **APIs & Services → Library**, enable **Google Calendar API** and **Gmail API**.
3. Under **Google Auth Platform**, set the app name and support email, choose **External**, leave it in **Testing**, and add your Gmail address under **Audience → Test users**.
4. Under **Data access**, add these scopes: `calendar.events`, `gmail.readonly`, `gmail.send`.
5. Under **Clients**, create an OAuth client of type **Web application** with this authorised redirect URI, exactly:
   `http://localhost:5173/apps/google`
6. Put the values in the repo-root `.env`:

   ```
   GOOGLE_CLIENT_ID=...
   GOOGLE_CLIENT_SECRET=...
   GOOGLE_REDIRECT_URI=http://localhost:5173/apps/google
   TOKEN_ENCRYPTION_KEY=...   # openssl rand -base64 32 | tr '+/' '-_'
   ```

7. Restart with `make dev`, open **Apps**, and press **Connect** on each service.

If the web app runs on another port or domain, change the redirect URI in both places.

## How it works

```
Apps page ── start ──► gateway ──► Python: saves a one-time state + PKCE verifier, returns Google's URL
   │
   └─► Google consent page ──► /apps/google?code&state
                                   │
                                   └─ finish (with the user's Jarvis login) ──► Python
                                        checks state belongs to this user, swaps code for tokens,
                                        encrypts the refresh token, saves it in google_connections

Chat / task / morning brief ──► tool ──► GoogleService ──► Google API
```

- The code comes back to a web app page, not a public API route, so only the signed-in user who started can finish.
- Only the refresh token is stored, encrypted with `TOKEN_ENCRYPTION_KEY`. Access tokens stay in memory.
- If access is withdrawn at Google, the connection is marked `expired` and Apps shows **Reconnect**.

| Tool | What it does | Approval |
|---|---|---|
| `list_calendar_events` | Read the main calendar | No |
| `search_email`, `read_email` | Read Gmail | No |
| `open_email_file` | Open a file in an email and keep it in Files. Needs file storage | No |
| `create_calendar_event` | Add an event, invite people | Every time |
| `send_email` | Send or reply, with files if asked. A bot may be allowed to send by itself, but an email with files still asks | Every time |

## What to know

- **Data:** email text that Jarvis reads goes to your LLM provider, and is saved in that chat's or task's history. Tool logs leave the content out.
- **Routines that start on an email:** the job worker (`python -m jarvis_ai.jobs`) looks for new email every minute. Email you send yourself never starts one.
- **Testing mode:** Google ends test users' access after 7 days, so you will need to reconnect weekly. Until you do, no email starts a routine. Jarvis tells you, and catches up on the last day's email once you reconnect.
- **Going public:** `gmail.readonly` is a restricted scope. Opening Jarvis to other people needs Google's verification and may need a security assessment.
