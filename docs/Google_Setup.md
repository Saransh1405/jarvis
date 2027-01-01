# Google: Calendar, Gmail and files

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

## Google's agent servers

From **1 February 2027** Google requires AI tools to reach Gmail, Calendar and Drive through its agent (MCP) servers ([terms](https://workspace.google.com/terms/ai-tools)). Google files always go that way. Gmail and Calendar go that way once you switch them over.

### Google files (Drive, Docs, Sheets, Slides)

Use a **second** Google Cloud project, so that these need no app review and stay apart from Gmail. The live site's address is used below; for your own machine use `http://localhost:5173`.

1. Create a project in Google Cloud Console.
2. Under **APIs & Services → Library**, enable: **Google Drive API**, **Google Docs API**, **Google Sheets API**, **Google Slides API**.
3. Enable the agent servers too, in Cloud Shell:

   ```bash
   gcloud services enable drivemcp.googleapis.com docsmcp.googleapis.com sheetsmcp.googleapis.com slidesmcp.googleapis.com
   ```

4. Under **Google Auth Platform**, set the app name and support email, choose **External**, and add your Gmail address under **Audience → Test users**.
5. Under **Data access**, add only `drive.file`.
6. Under **Clients**, create a **Web application** client. **Tick “Use this client for an AI-powered agent”** (it can't be changed later). Redirect URI: `https://sidekickpro.online/apps/google-files`
7. On the server add `GOOGLE_FILES_CLIENT_ID` and `GOOGLE_FILES_CLIENT_SECRET`, and restart. `TOKEN_ENCRYPTION_KEY` and `WEB_APP_URL` must be set.
8. Open **Apps → Google files → Pick files**, then choose which bots may use each one.

### Moving Gmail and Calendar

1. In the first project, enable the servers: `gcloud services enable gmailmcp.googleapis.com calendarmcp.googleapis.com`
2. Create a **new** Web application client with “Use this client for an AI-powered agent” ticked, and the same redirect URI as before.
3. On the server put its ID and secret in `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`, set `GOOGLE_AGENT_SERVERS=true`, and restart.
4. Everyone connects Gmail and Calendar again in **Apps**.

To go back, restore the old ID and secret, set `GOOGLE_AGENT_SERVERS=false`, and connect again.

What is different once switched:

| | |
|---|---|
| Files in emails | Google's Gmail server can't download them. Bots can't open them; attach the file in the chat instead. Sending files still works |
| Sending and inviting | Always asks first, even for a bot you allowed to do it by itself, because Google requires your yes |
| Routines that start on an email | Look every 10 minutes, not every minute, to stay inside Google's daily limit (5,000 calls for the whole project, free) |
| Waiting for a reply | Looks every 5 minutes at first |

### What bots may do with files

| Tool | What it does | Approval |
|---|---|---|
| `read_google_file` | Read a file. A sheet comes with its column sums, worked out by code | No |
| `add_sheet_rows` | Add rows at the bottom of a sheet | Asks; may be allowed for a bot. A shared sheet always asks |
| `change_sheet_cells`, `edit_google_file`, `add_slide` | Change cells, replace or add words, add a slide | Every time |
| `create_google_file` | Make a Doc, Sheet or Slides | Every time |

No bot can delete, share or move a file, or search the rest of your Drive, and formulas are never written. Disconnecting removes the file list and the access; text already read stays in that chat's or task's history.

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
